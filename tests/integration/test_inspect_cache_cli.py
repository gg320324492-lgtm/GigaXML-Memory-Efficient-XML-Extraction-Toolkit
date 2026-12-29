"""Integration tests for the opt-in ``inspect`` cache (WS9).

They drive the real CLI handler: default-off filesystem/output invariance,
cold miss and warm hit, option/content/version invalidation, corrupt-entry
fallback, concurrent subprocesses, clear command, stdin refusal and exact
stdout byte identity with the cache on and off.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gigaxml.cli import main
from gigaxml.cli_pkg import inspect_cmd as inspect_cmd_module
from gigaxml.inspect import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_PATHS,
    DEFAULT_VALUE_SAMPLE_RECORDS,
    inspect_document,
)
from gigaxml.inspection import cache

REPO_ROOT = Path(__file__).resolve().parents[2]
XML = "<root><item><v>1</v></item><item><v>2</v></item></root>"
SAMPLE = (
    "<catalog><products>"
    '<product id="1"><name>Alpha</name><price currency="USD">10.50</price></product>'
    '<product id="2"><name>Beta</name><price currency="EUR">20.25</price></product>'
    "</products></catalog>"
)


def _write_source(tmp_path: Path, text: str = XML, name: str = "doc.xml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _counting_inspect(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = inspect_cmd_module.inspect_document

    def counting(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(inspect_cmd_module, "inspect_document", counting)
    return calls


def _plain_key(source: Path) -> dict[str, object]:
    digest, size = cache.hash_source(source)
    return cache.cache_key(
        str(source),
        digest,
        size,
        max_paths=DEFAULT_MAX_PATHS,
        max_depth=DEFAULT_MAX_DEPTH,
        collect_values=False,
        value_sample_records=DEFAULT_VALUE_SAMPLE_RECORDS,
        sample_bytes=None,
        sample_records=None,
    )


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return env


def test_cache_is_off_by_default_and_touches_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)

    def fail_default() -> Path:
        raise AssertionError("default cache dir must not be consulted when cache is off")

    monkeypatch.setattr(inspect_cmd_module, "default_cache_dir", fail_default)
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))

    assert main(["inspect", str(source), "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["candidates"][0]["path"] == "/root/item"
    assert captured.err == ""
    assert main(["inspect", str(source)]) == 0
    assert "record candidates" in capsys.readouterr().out
    after = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    assert after == before


def test_cache_cold_miss_then_warm_hit_uses_default_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "default-cache"
    monkeypatch.setattr(inspect_cmd_module, "default_cache_dir", lambda: cache_dir)
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source), "--json", "--cache"]) == 0
    first = capsys.readouterr()
    assert len(calls) == 1
    entries = [p for p in cache_dir.iterdir() if p.suffix == ".json"]
    assert len(entries) == 1
    envelope = json.loads(entries[0].read_text(encoding="utf-8"))
    assert envelope["key"] == _plain_key(source)

    assert main(["inspect", str(source), "--json", "--cache"]) == 0
    second = capsys.readouterr()
    assert len(calls) == 1
    assert second.out == first.out and second.err == first.err


def test_cache_dir_implies_cache_and_matches_no_cache_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path, SAMPLE)
    cache_dir = tmp_path / "cache"
    assert main(["inspect", str(source), "--json"]) == 0
    baseline = capsys.readouterr()
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    cold = capsys.readouterr()
    assert len(calls) == 1
    assert (cold.out, cold.err) == (baseline.out, baseline.err)

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    warm = capsys.readouterr()
    assert len(calls) == 1
    assert (warm.out, warm.err) == (baseline.out, baseline.err)
    assert len([p for p in cache_dir.iterdir() if p.suffix == ".json"]) == 1


def test_text_and_generated_config_match_on_cache_hits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path, SAMPLE)
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source)]) == 0
    baseline_text = capsys.readouterr().out
    config = tmp_path / "config.yaml"
    assert main(["inspect", str(source), "--generate-config", str(config)]) == 0
    baseline_config = config.read_bytes()
    capsys.readouterr()
    calls.clear()

    assert (
        main(
            [
                "inspect",
                str(source),
                "--generate-config",
                str(config),
                "--cache-dir",
                str(cache_dir),
            ]
        )
        == 0
    )
    cold_config = capsys.readouterr()
    assert len(calls) == 1
    assert config.read_bytes() == baseline_config
    assert (
        main(
            [
                "inspect",
                str(source),
                "--generate-config",
                str(config),
                "--cache-dir",
                str(cache_dir),
            ]
        )
        == 0
    )
    warm_config = capsys.readouterr()
    assert len(calls) == 1
    assert (warm_config.out, warm_config.err) == (cold_config.out, cold_config.err)
    assert config.read_bytes() == baseline_config

    assert main(["inspect", str(source), "--cache-dir", str(cache_dir)]) == 0
    cached_text = capsys.readouterr().out
    assert cached_text == baseline_text
    assert len(calls) == 1

    assert (
        main(
            [
                "inspect",
                str(source),
                "--json",
                "--generate-config",
                str(config),
                "--cache-dir",
                str(cache_dir),
            ]
        )
        == 0
    )
    cold_json = capsys.readouterr()
    assert (
        main(
            [
                "inspect",
                str(source),
                "--json",
                "--generate-config",
                str(config),
                "--cache-dir",
                str(cache_dir),
            ]
        )
        == 0
    )
    warm_json = capsys.readouterr()
    assert json.loads(warm_json.out)
    assert (warm_json.out, warm_json.err) == (cold_json.out, cold_json.err)
    assert config.read_bytes() == baseline_config


def test_report_options_participate_in_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(
        tmp_path,
        "<root>" + "".join(f"<item><v>{number}</v></item>" for number in range(1, 6)) + "</root>",
    )
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)
    variants = [
        ("--infer-types", "--infer-types-sample", "1"),
        ("--infer-types", "--infer-types-sample", "2"),
        ("--infer-types-all",),
        ("--sample-bytes", "40"),
        ("--sample-records", "1"),
        ("--max-paths", "2"),
        ("--max-depth", "2"),
    ]
    for extra in variants:
        assert main(["inspect", str(source), "--json", *extra]) == 0
        baseline = capsys.readouterr()
        before = len(calls)
        assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir), *extra]) == 0
        cold = capsys.readouterr()
        assert len(calls) == before + 1
        assert (cold.out, cold.err) == (baseline.out, baseline.err)
        before = len(calls)
        assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir), *extra]) == 0
        warm = capsys.readouterr()
        assert len(calls) == before
        assert (warm.out, warm.err) == (baseline.out, baseline.err)
    assert len([p for p in cache_dir.iterdir() if p.suffix == ".json"]) == len(variants)


def test_content_change_with_same_size_and_mtime_invalidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    first = "<root><i><v>1</v></i><i><v>2</v></i></root>"
    second = "<root><j><v>1</v></j><j><v>2</v></j></root>"
    assert len(first.encode()) == len(second.encode())
    source = _write_source(tmp_path, first)
    original = source.stat()
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    first_out = capsys.readouterr()
    assert len(calls) == 1 and "/root/i" in first_out.out

    source.write_text(second, encoding="utf-8")
    os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert source.stat().st_size == original.st_size
    assert source.stat().st_mtime_ns == original.st_mtime_ns

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    second_out = capsys.readouterr()
    assert len(calls) == 2
    assert "/root/j" in second_out.out and "/root/i" not in second_out.out
    assert main(["inspect", str(source), "--json"]) == 0
    assert capsys.readouterr().out == second_out.out


def test_tool_version_change_invalidates_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    first = capsys.readouterr()
    assert len(calls) == 1
    monkeypatch.setattr(cache, "TOOL_VERSION", "999.0.0")
    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    second = capsys.readouterr()
    assert len(calls) == 2
    assert second.out == first.out
    assert len([p for p in cache_dir.iterdir() if p.suffix == ".json"]) == 2


@pytest.mark.parametrize("damage", ["truncate", "garbage", "empty"])
def test_corrupt_or_truncated_entry_falls_back_to_full_inspect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    damage: str,
) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    first = capsys.readouterr()
    assert len(calls) == 1
    entries = [p for p in cache_dir.iterdir() if p.suffix == ".json"]
    assert len(entries) == 1
    data = entries[0].read_bytes()
    if damage == "truncate":
        entries[0].write_bytes(data[: len(data) // 2])
    elif damage == "garbage":
        entries[0].write_bytes(b"{not json")
    else:
        entries[0].write_bytes(b"")

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    second = capsys.readouterr()
    assert len(calls) == 2
    assert second.out == first.out and second.err == first.err
    assert cache.load_cached_report(cache_dir, _plain_key(source)) == inspect_document(source)


def test_concurrent_cli_inspections_share_cache_safely(tmp_path: Path) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "cache"
    command = [
        sys.executable,
        "-m",
        "gigaxml.cli",
        "inspect",
        str(source),
        "--json",
        "--cache",
        "--cache-dir",
        str(cache_dir),
    ]
    processes = [
        subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(REPO_ROOT),
            env=_env(),
        )
        for _ in range(3)
    ]
    results = [process.communicate(timeout=60) for process in processes]
    for process, (stdout, stderr) in zip(processes, results, strict=True):
        assert process.returncode == 0, stderr
        assert stdout == results[0][0]
    entries = [p for p in cache_dir.iterdir() if p.suffix == ".json"]
    assert len(entries) == 1
    json.loads(entries[0].read_text(encoding="utf-8"))
    assert not [p for p in cache_dir.iterdir() if p.name.endswith(".tmp")]


def test_cache_on_and_off_produce_identical_stdout_bytes(tmp_path: Path) -> None:
    source = _write_source(tmp_path, SAMPLE)
    cache_dir = tmp_path / "cache"
    env = _env()
    base_command = [sys.executable, "-m", "gigaxml.cli", "inspect", str(source)]
    cache_args = ["--cache", "--cache-dir", str(cache_dir)]
    for mode in (["--json"], ["--json", "--infer-types"], []):
        base = subprocess.run(
            [*base_command, *mode],
            capture_output=True,
            cwd=str(REPO_ROOT),
            env=env,
            check=False,
        )
        cold = subprocess.run(
            [*base_command, *mode, *cache_args],
            capture_output=True,
            cwd=str(REPO_ROOT),
            env=env,
            check=False,
        )
        warm = subprocess.run(
            [*base_command, *mode, *cache_args],
            capture_output=True,
            cwd=str(REPO_ROOT),
            env=env,
            check=False,
        )
        assert base.returncode == cold.returncode == warm.returncode == 0
        assert base.stdout == cold.stdout == warm.stdout
        assert base.stderr == cold.stderr == warm.stderr == b""


def test_clear_cache_command_removes_entries_and_leaves_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "cache"
    calls = _counting_inspect(monkeypatch)
    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    capsys.readouterr()
    assert len(calls) == 1
    unrelated = cache_dir / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")

    assert main(["inspect", "--clear-cache", "--cache-dir", str(cache_dir)]) == 0
    cleared = capsys.readouterr()
    assert "cleared 1 cache entries" in cleared.out
    assert unrelated.exists()
    assert [p for p in cache_dir.iterdir() if p.suffix == ".json"] == []

    assert main(["inspect", str(source), "--json", "--cache-dir", str(cache_dir)]) == 0
    capsys.readouterr()
    assert len(calls) == 2

    missing = tmp_path / "missing-cache"
    assert main(["inspect", "--clear-cache", "--cache-dir", str(missing)]) == 0
    assert "cleared 0 cache entries" in capsys.readouterr().out
    assert not missing.exists()

    assert main(["inspect", str(source), "--clear-cache", "--cache-dir", str(cache_dir)]) == 2
    refused = capsys.readouterr()
    assert "cannot be combined with a source" in refused.err
    assert len([p for p in cache_dir.iterdir() if p.suffix == ".json"]) == 1


def test_clear_cache_uses_default_dir_when_no_cache_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)
    cache_dir = tmp_path / "default-cache"
    monkeypatch.setattr(inspect_cmd_module, "default_cache_dir", lambda: cache_dir)
    assert main(["inspect", str(source), "--json", "--cache"]) == 0
    capsys.readouterr()
    assert len([p for p in cache_dir.iterdir() if p.suffix == ".json"]) == 1

    assert main(["inspect", "--clear-cache"]) == 0
    cleared = capsys.readouterr()
    assert "cleared 1 cache entries" in cleared.out
    assert [p for p in cache_dir.iterdir() if p.suffix == ".json"] == []


def test_cache_is_skipped_for_stdin(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "gigaxml.cli",
            "inspect",
            "-",
            "--json",
            "--cache",
            "--cache-dir",
            str(cache_dir),
        ],
        input=SAMPLE.encode("utf-8"),
        capture_output=True,
        cwd=str(REPO_ROOT),
        env=_env(),
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert b"cache skipped for standard input" in completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["candidates"][0]["path"] == "/catalog/products/product"
    assert not cache_dir.exists()


def test_failed_inspect_does_not_create_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = _write_source(tmp_path, "<root><unclosed></root>", "broken.xml")
    cache_dir = tmp_path / "cache"
    assert main(["inspect", str(broken)]) == 1
    baseline = capsys.readouterr()
    assert main(["inspect", str(broken), "--cache", "--cache-dir", str(cache_dir)]) == 1
    cached = capsys.readouterr()
    assert cached.err == baseline.err
    assert not cache_dir.exists()

    missing = tmp_path / "missing.xml"
    assert main(["inspect", str(missing), "--cache", "--cache-dir", str(cache_dir)]) == 1
    assert "missing.xml" in capsys.readouterr().err
    assert not cache_dir.exists()


def test_empty_cache_dir_and_missing_source_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_source(tmp_path)
    assert main(["inspect", str(source), "--cache-dir", ""]) == 2
    assert "--cache-dir must not be empty" in capsys.readouterr().err
    assert main(["inspect"]) == 2
    assert "source" in capsys.readouterr().err
