"""Regressions from the v1.3 deep test report: artifacts, input errors, YAML keys, workers.

Each test here reproduces one of the CLI findings (D-1, D-5, D-6, D-10). The assertions
are on the observable contract: the exit code, the message, and the files left behind.
"""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from gigaxml.cli import EXIT_ERROR, main

SOURCE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    "<catalog><products>"
    '<product id="1"><name>Alpha</name></product>'
    '<product id="2"><name>Beta</name></product>'
    "</products></catalog>"
)

CONFIG = 'record: /catalog/products/product\nfields:\n  id:\n    path: "@id"\n'
QUARANTINE = (
    "record: /catalog/products/product\n"
    "on_error: quarantine\n"
    "fields:\n"
    "  id:\n"
    '    path: "@id"\n'
    "    type: int\n"
)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "a.xml").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "cfg.yaml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "q.yaml").write_text(QUARANTINE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _extract(*args: str) -> int:
    return main(["extract", *args])


# --- D-1: every reserved artifact path is checked before anything is written ---


@pytest.mark.parametrize(
    "args",
    [
        ["extract", "a.xml", "-c", "cfg.yaml", "-o", "run-report.json", "--format", "csv"],
        [
            "sample",
            "a.xml",
            "-c",
            "cfg.yaml",
            "-n",
            "1",
            "-o",
            "run-report.json",
            "--format",
            "csv",
        ],
        ["extract", "a.xml", "-c", "q.yaml", "-o", "rejected.jsonl", "--format", "jsonl"],
        ["extract", "a.xml", "-c", "q.yaml", "-o", "out.csv", "--report", "rejected.jsonl"],
        [
            "extract",
            "a.xml",
            "-c",
            "cfg.yaml",
            "-o",
            "ck",
            "--checkpoint-every",
            "1",
            "--report",
            "ck/checkpoint.json",
        ],
    ],
)
def test_reserved_artifact_names_are_refused_before_writing(
    workspace: Path, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(args)
    message = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "same file" in message
    # Nothing was created or overwritten by the refused run.
    assert not (workspace / "out.csv").exists()
    assert not (workspace / "run-report.json").exists()
    assert not (workspace / "rejected.jsonl").exists()
    assert not (workspace / "rejected.jsonl.tmp").exists()
    assert not (workspace / "ck").exists()


def test_report_on_the_default_rejection_log_is_refused(workspace: Path) -> None:
    code = _extract("a.xml", "-c", "q.yaml", "-o", "out.csv", "--report", "rejected.jsonl")
    assert code == EXIT_ERROR
    assert not (workspace / "out.csv").exists()
    assert not (workspace / "rejected.jsonl").exists()


# --- D-5: user input errors take the exit-1 path, not the internal-error path ---


def test_a_non_utf8_config_is_a_config_error(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "badenc.yaml").write_bytes(b"record: /x\nfields:\n  id:\n    path: \xff\xfe\n")
    code = _extract("a.xml", "-c", "badenc.yaml", "-o", "out.csv")
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "not valid UTF-8" in err
    assert "bug in gigaxml" not in err


def test_a_corrupt_gzip_is_reported_as_a_failed_run(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = gzip.compress(SOURCE.encode("utf-8"))
    (workspace / "broken.xml.gz").write_bytes(
        payload[:10] + b"\x00\x01\x02\x03\x04\x05\x06\x07" + payload[18:]
    )
    code = _extract("broken.xml.gz", "-c", "cfg.yaml", "-o", "out.csv", "--report", "report.json")
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "compressed document" in err
    assert "bug in gigaxml" not in err
    assert (workspace / "report.json").is_file()
    assert '"status": "failed"' in (workspace / "report.json").read_text(encoding="utf-8")


def test_a_truncated_gzip_is_reported_as_a_failed_run(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = gzip.compress(SOURCE.encode("utf-8"))
    (workspace / "trunc.xml.gz").write_bytes(payload[: len(payload) // 2])
    code = _extract("trunc.xml.gz", "-c", "cfg.yaml", "-o", "out.csv", "--report", "report.json")
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "compressed document" in err
    assert "bug in gigaxml" not in err
    assert (workspace / "report.json").is_file()


@pytest.mark.parametrize(
    "args",
    [
        ["generate", "--size", "0", "-o", "generated.xml"],
        ["generate", "--size", "1XB", "-o", "generated.xml"],
        ["generate", "--size", "1MB", "--namespace", 'urn:bad"quote', "-o", "generated.xml"],
    ],
)
def test_invalid_generate_arguments_are_user_errors(
    workspace: Path, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(args)
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "bug in gigaxml" not in err
    assert not (workspace / "generated.xml").exists()


# --- D-6: duplicate YAML keys are refused rather than silently overwritten ---


@pytest.mark.parametrize(
    "text",
    [
        "record: /catalog/products/product\n"
        "fields:\n  id:\n    path: '@id'\n  id:\n    path: name\n",
        "record: /catalog/products/product\nrecord: /catalog/products/product\n"
        "fields:\n  id:\n    path: '@id'\n",
    ],
)
def test_duplicate_yaml_keys_are_refused(
    workspace: Path, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "dup.yaml").write_text(text, encoding="utf-8")
    code = _extract("a.xml", "-c", "dup.yaml", "-o", "out.csv")
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "duplicate key" in err
    assert not (workspace / "out.csv").exists()


# --- D-10: parallel workers refuse UTF-16 by name, not with a 0-match message ---


def test_parallel_workers_refuse_utf16_input_cleanly(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace / "u16.xml").write_bytes(SOURCE.encode("utf-16"))
    code = _extract("u16.xml", "-c", "cfg.yaml", "-o", "out.csv", "--workers", "2")
    err = capsys.readouterr().err
    assert code == EXIT_ERROR
    assert "does not support UTF-16/UTF-32 input" in err
    assert "matched 0 elements" not in err
