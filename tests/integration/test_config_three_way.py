"""WS4: CLI, web and desktop render the same config bytes and the same errors.

The three surfaces share :func:`gigaxml.inspection.candidate_config.render_config` and
:func:`gigaxml.config_shape.parse_config`; these tests pin that they actually agree on
a namespaced fixture, on a multi-candidate report, and on the error messages a bad
config produces.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gigaxml.cli import main
from gigaxml.config_shape import ConfigValidationError, normalize_config, parse_config
from gigaxml.errors import ConfigError, FieldPathError, InspectionError
from gigaxml.gui.field_rows import FieldRow, validate
from gigaxml.gui.inspect_report import parse_report
from gigaxml.inspect import inspect_document
from gigaxml.inspection.candidate_config import render_config
from gigaxml.web.server import Workbench
from gigaxml.web.workspace import config_from_candidate, render_candidate_config

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _cli_generated_config(
    source: Path,
    target: Path,
    *,
    candidate: int | None = None,
    capsys: pytest.CaptureFixture[str],
) -> str:
    argv = ["inspect", str(source), "--generate-config", str(target)]
    if candidate is not None:
        argv.extend(["--candidate", str(candidate)])
    assert main(argv) == 0
    capsys.readouterr()
    return target.read_text(encoding="utf-8")


def test_cli_web_and_desktop_render_the_same_namespaced_config_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = FIXTURES / "shadowed.xml"
    report = inspect_document(source)
    assert len(report.candidates) == 1

    cli_text = _cli_generated_config(source, tmp_path / "cli.yaml", capsys=capsys)
    desktop_text = render_config(parse_report(report.to_dict()))
    workbench = Workbench(state_dir=tmp_path / "state")
    candidate = {**report.to_dict()["candidates"][0], "source": report.source}
    web_payload = workbench.generate_config({"candidate": candidate})
    web_text = web_payload["yaml"]

    assert cli_text == desktop_text == web_text
    assert "namespaces:" in cli_text
    assert "a: urn:outer" in cli_text


def test_cli_web_and_desktop_render_the_same_multi_candidate_config_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = FIXTURES / "namespaced.xml"
    report = inspect_document(source)
    assert len(report.candidates) > 2

    cli_text = _cli_generated_config(
        source, tmp_path / "cli.yaml", candidate=2, capsys=capsys
    )
    desktop_text = render_config(parse_report(report.to_dict()), candidate_index=2)
    web_text = render_candidate_config(report.to_dict(), candidate_index=2)

    assert cli_text == desktop_text == web_text


_BAD_CONFIGS: list[tuple[object, str]] = [
    (
        [],
        "<config> must contain a mapping at the top level, got list",
    ),
    (
        {"record": "/x", "fields": {"a": {"path": "a"}}, "extra": 1},
        "unknown key(s) ['extra'] in the top level of <config>; allowed keys are "
        "['fields', 'namespaces', 'on_error', 'record', 'schema', 'version']",
    ),
    (
        {"version": 2, "record": "/x", "fields": {"a": {"path": "a"}}},
        "<config> declares config version 2, but this build reads version 1. "
        "Set 'version: 1', or remove the key if the file predates versioning.",
    ),
    (
        {"fields": {"a": {"path": "a"}}},
        "<config> must set 'record' to a non-empty element path string, got None",
    ),
    (
        {"record": "/x", "namespaces": {1: "urn:x"}, "fields": {"a": {"path": "a"}}},
        "namespace prefix 1 in <config> must be a string",
    ),
    (
        {"record": "/x", "namespaces": {"c": ""}, "fields": {"a": {"path": "a"}}},
        "namespace prefix 'c' in <config> must map to a non-empty URI string, got ''",
    ),
    (
        {"record": "/x"},
        "<config> must define 'fields'",
    ),
    (
        {"record": "/x", "fields": {}},
        "'fields' in <config> is empty; nothing would be extracted",
    ),
    (
        {"record": "/x", "fields": {1: {"path": "a"}}},
        "field name 1 in <config> must be a non-empty string",
    ),
    (
        {"record": "/x", "fields": {"a": {"path": "a", "type": "text"}}},
        "field 'a' in <config> declares unsupported type 'text'; supported types are "
        "['bool', 'date', 'decimal', 'float', 'int', 'string']",
    ),
    (
        {"record": "/x", "fields": {"a": {"path": "a", "required": "yes"}}},
        "field 'a' in <config> must set 'required' to true or false, got 'yes'",
    ),
    (
        {"record": "/x", "fields": {"a": {"path": "a"}}, "on_error": "skip"},
        "unsupported on_error value 'skip'; supported values are ['abort', 'quarantine']",
    ),
    (
        {"record": "/x", "fields": {"a": {"path": "a"}}, "schema": ""},
        "<config> must set 'schema' to a path string, got ''",
    ),
]


@pytest.mark.parametrize(("payload", "expected"), _BAD_CONFIGS)
def test_config_error_messages_are_identical_across_cli_and_web(
    payload: object, expected: str
) -> None:
    with pytest.raises(ConfigError) as cli_error:
        parse_config(payload)
    with pytest.raises(ConfigValidationError) as web_error:
        normalize_config(payload)
    assert str(cli_error.value) == expected
    assert str(web_error.value) == expected


def test_desktop_field_validation_uses_the_cli_message() -> None:
    result = validate(
        [FieldRow(name="a", path="a", type_name="text")],
        record_path="/x",
        source="<config>",
    )
    assert result.ok is False
    assert result.message == (
        "field 'a' in <config> declares unsupported type 'text'; supported types are "
        "['bool', 'date', 'decimal', 'float', 'int', 'string']"
    )

    with pytest.raises(FieldPathError) as cli_error:
        parse_config({"record": "/x", "fields": {"a": {"path": "/abs"}}})
    path_result = validate(
        [FieldRow(name="a", path="/abs")], record_path="/x", source="<config>"
    )
    assert path_result.ok is False
    assert path_result.message == str(cli_error.value)


def test_web_and_cli_agree_on_a_candidate_with_unexpressible_namespaces() -> None:
    candidate = {
        "path": "/catalog/products/product",
        "attribute_names": [],
        "child_tags": ["c:name"],
        "missing_namespaces": ["c"],
    }
    with pytest.raises(InspectionError) as cli_error:
        render_config({"source": "x.xml", "candidates": [candidate]})
    with pytest.raises(ConfigValidationError) as web_error:
        config_from_candidate(candidate)
    assert str(web_error.value) == str(cli_error.value)
