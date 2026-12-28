"""WS5: bounded ``--infer-types`` and opt-in preliminary ``inspect`` sampling."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest
import yaml

from gigaxml.cli import main
from gigaxml.gui.inspect_report import parse_report
from gigaxml.inspect import inspect_document
from gigaxml.inspection.candidate_config import render_config


def _write(tmp_path: Path, text: str, name: str = "doc.xml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _head_tail(tmp_path: Path) -> Path:
    head = "".join(f"<item><v>{number}</v></item>" for number in range(1, 4))
    tail = "<item><v>tail</v></item>"
    return _write(tmp_path, f"<root>{head}{tail}</root>", "head_tail.xml")


def _inspect_json(source: Path, *extra: str) -> dict:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        assert main(["inspect", str(source), "--json", *extra]) == 0
    return json.loads(buffer.getvalue())


def test_infer_types_default_is_bounded_and_annotated(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    report = inspect_document(source, collect_values=True, value_sample_records=2)

    assert report.value_sampling == {
        "bounded": True,
        "sampled_records": 2,
        "sample_limit": 2,
        "complete": False,
    }
    assert report.value_samples["/root/item"]["v"].values == ("1", "2")
    text = render_config(report, infer_types=True)
    assert "type: int" in text
    assert "first 2 sampled record(s)" in text
    assert "limit 2 per path" in text
    assert "adjust them by hand if the tail differs" in text

    full = inspect_document(source, collect_values=True, value_sample_records=None)
    assert full.value_sampling == {
        "bounded": False,
        "sampled_records": 4,
        "sample_limit": None,
        "complete": True,
    }
    assert full.value_samples["/root/item"]["v"].values == ("1", "2", "3", "tail")
    full_text = render_config(full, infer_types=True)
    assert "type: string" in full_text
    assert "4 sampled record(s) across the document" in full_text
    assert "first 2 sampled record(s)" not in full_text


def test_infer_types_default_limit_is_two_thousand(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "<root>" + "".join("<i><v>1</v></i>" for _ in range(2001)) + "</root>",
    )
    report = inspect_document(source, collect_values=True)
    assert report.value_sampling["bounded"] is True
    assert report.value_sampling["sample_limit"] == 2000
    assert report.value_sampling["sampled_records"] == 2000
    assert report.value_sampling["complete"] is False
    assert report.value_samples["/root/i"]["v"].observed == 2000

    full = inspect_document(source, collect_values=True, value_sample_records=None)
    assert full.value_sampling["bounded"] is False
    assert full.value_sampling["sample_limit"] is None
    assert full.value_sampling["sampled_records"] == 2001
    assert full.value_sampling["complete"] is True


def test_infer_types_json_serializes_value_samples_and_metadata(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    payload = _inspect_json(source, "--infer-types", "--infer-types-sample", "2")

    assert payload["value_sampling"] == {
        "truncated": False,
        "bounded": True,
        "sampled_records": 2,
        "sample_limit": 2,
        "complete": False,
    }
    sample = payload["value_samples"]["/root/item"]["v"]
    assert sample == {"values": ["1", "2"], "observed": 2, "truncated": False}
    assert "preliminary" not in payload
    assert "complete" not in payload

    full = _inspect_json(source, "--infer-types-all")
    assert full["value_sampling"]["bounded"] is False
    assert full["value_sampling"]["sample_limit"] is None
    assert full["value_sampling"]["sampled_records"] == 4
    assert full["value_sampling"]["complete"] is True
    assert full["value_samples"]["/root/item"]["v"]["values"] == ["1", "2", "3", "tail"]


def test_infer_types_cli_config_annotation_and_all_opt_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _head_tail(tmp_path)
    bounded = tmp_path / "bounded.yaml"
    assert (
        main(
            [
                "inspect",
                str(source),
                "--generate-config",
                str(bounded),
                "--infer-types",
                "--infer-types-sample",
                "2",
            ]
        )
        == 0
    )
    capsys.readouterr()
    text = bounded.read_text(encoding="utf-8")
    assert "type: int" in text
    assert "first 2 sampled record(s)" in text
    assert "limit 2 per path" in text
    assert yaml.safe_load(text)["fields"]["v"]["type"] == "int"

    full = tmp_path / "full.yaml"
    assert (
        main(
            [
                "inspect",
                str(source),
                "--generate-config",
                str(full),
                "--infer-types-all",
            ]
        )
        == 0
    )
    capsys.readouterr()
    full_text = full.read_text(encoding="utf-8")
    assert "type: string" in full_text
    assert "4 sampled record(s) across the document" in full_text
    assert "first 2 sampled record(s)" not in full_text


def test_value_sampling_caps_are_preserved(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "<root>" + "".join(f"<i><v>{number}</v></i>" for number in range(40)) + "</root>",
    )
    report = inspect_document(source, collect_values=True, value_sample_records=None)
    sample = report.value_samples["/root/i"]["v"]
    assert len(sample.values) == 32
    assert sample.truncated is True
    assert report.values_truncated is True
    assert report.value_sampling["complete"] is False


def test_sample_bytes_stops_early_and_marks_preliminary(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    report = inspect_document(source, sample_bytes=60)

    assert report.preliminary is True
    assert report.complete is False
    assert report.sampled_bytes == 60
    assert report.sampled_records is not None and report.sampled_records >= 1
    assert report.entry_for("/root/item/v") is not None
    assert "PRELIMINARY" in report.to_text()
    payload = report.to_dict()
    assert payload["preliminary"] is True
    assert payload["complete"] is False
    assert payload["sampled_bytes"] == 60
    assert payload["sampled_records"] == report.sampled_records
    assert "PRELIMINARY" in render_config(report)

    full = inspect_document(source)
    assert full.preliminary is False
    assert full.complete is True
    assert full.entry_for("/root/item/v") is not None
    full_payload = full.to_dict()
    assert "preliminary" not in full_payload
    assert "complete" not in full_payload
    assert "sampled_bytes" not in full_payload
    assert "sampled_records" not in full_payload
    assert "value_samples" not in full_payload
    assert full_payload["value_sampling"] == {"truncated": False}


def test_sample_records_stops_after_n_records(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    report = inspect_document(source, sample_records=2)

    assert report.preliminary is True
    assert report.complete is False
    assert report.sampled_records == 2
    assert report.entry_for("/root/item/v") is not None
    assert report.entry_for("/root/item/v").count == 2

    full = inspect_document(source)
    assert full.entry_for("/root/item/v").count == 4


def test_sample_bytes_covering_the_whole_file_is_complete(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    report = inspect_document(source, sample_bytes=source.stat().st_size + 10)

    assert report.preliminary is False
    assert report.complete is True
    assert report.sampled_bytes == source.stat().st_size
    assert report.sampled_records == 4
    payload = report.to_dict()
    assert payload["preliminary"] is False
    assert payload["complete"] is True
    assert payload["sampled_bytes"] == source.stat().st_size


def test_preliminary_recall_when_head_covers_all_paths(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "<root>"
        + "".join(f"<item><a>{number}</a><b>{number}</b></item>" for number in range(3))
        + "</root>",
    )
    full = inspect_document(source)
    partial = inspect_document(source, sample_bytes=50)

    assert partial.preliminary is True
    assert {entry.path for entry in partial.paths} == {entry.path for entry in full.paths}
    assert partial.candidates and partial.candidates[0].path == "/root/item"


def test_sample_bytes_accepts_suffixes(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "<root>" + "".join(f"<i><v>{number}</v></i>" for number in range(100)) + "</root>",
    )
    assert _inspect_json(source, "--sample-bytes", "1KB")["sampled_bytes"] == 1000
    assert _inspect_json(source, "--sample-bytes", "1KiB")["sampled_bytes"] == 1024


@pytest.mark.parametrize(
    "flag",
    ["--sample-bytes", "--sample-records", "--infer-types-sample"],
)
def test_sample_flags_reject_non_positive_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    source = _head_tail(tmp_path)
    with pytest.raises(SystemExit) as info:
        main(["inspect", str(source), flag, "0"])
    assert info.value.code == 2
    assert "at least 1" in capsys.readouterr().err


def test_preliminary_with_infer_types_marks_sampling_incomplete(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    payload = _inspect_json(source, "--infer-types", "--sample-records", "2")

    assert payload["preliminary"] is True
    assert payload["complete"] is False
    assert payload["value_sampling"]["complete"] is False
    assert payload["value_samples"]["/root/item"]["v"]["values"] == ["1", "2"]


def test_shared_report_round_trips_sampling_metadata(tmp_path: Path) -> None:
    source = _head_tail(tmp_path)
    report = inspect_document(source, collect_values=True, value_sample_records=2)
    parsed = parse_report(report.to_dict())
    assert parsed is not None
    assert parsed.value_sampling["bounded"] is True
    assert parsed.value_samples["/root/item"]["v"].values == ("1", "2")
    assert parsed.to_dict() == report.to_dict()
    assert parsed.has_warnings
    assert any("first 2 sampled record(s)" in line for line in parsed.warnings())
