"""The parser-free config renderer must agree with ``inspect --generate-config``.

The desktop panels need to turn a candidate into a config without starting an
``inspect`` child. That is only safe if the pure renderer produces exactly the same
bytes as the CLI's generator -- same header comments, same field order, same
inferred types and evidence, same error messages. These tests compare the two
implementations directly rather than pinning a hand-written expected string.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from gigaxml.config import load_config
from gigaxml.errors import InspectionError
from gigaxml.gui.inspect_report import parse_report
from gigaxml.inspect import generate_config, infer_field_type, inspect_document
from gigaxml.inspection.candidate_config import (
    field_name,
    infer_type_from_values,
    render_config,
    unique_field_name,
)
from gigaxml.inspection.models import Candidate

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize("fixture", ["tiny.xml", "namespaced.xml"])
@pytest.mark.parametrize("infer_types", [False, True])
def test_render_config_matches_the_cli_generator(
    fixture: str, infer_types: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    report = inspect_document(FIXTURES / fixture, collect_values=infer_types)
    assert report.candidates, "the fixture no longer produces candidates"
    for index in range(1, len(report.candidates) + 1):
        expected = generate_config(report, candidate_index=index, infer_types=infer_types)
        capsys.readouterr()
        actual = render_config(report, candidate_index=index, infer_types=infer_types)
        assert actual == expected, f"candidate {index} of {fixture} drifted"


def test_render_config_accepts_the_gui_report_shape() -> None:
    """The desktop report is parsed from JSON and has no ``value_samples``."""
    report = inspect_document(FIXTURES / "tiny.xml", collect_values=True)
    gui_report = parse_report(report.to_dict())
    assert gui_report is not None
    for index in range(1, len(report.candidates) + 1):
        assert render_config(gui_report, candidate_index=index) == generate_config(
            report, candidate_index=index
        )

    samples = {
        path: {slot: sample.values for slot, sample in by_slot.items()}
        for path, by_slot in report.value_samples.items()
    }
    for index in range(1, len(report.candidates) + 1):
        assert render_config(
            gui_report, candidate_index=index, infer_types=True, value_samples=samples
        ) == generate_config(report, candidate_index=index, infer_types=True)


def test_render_config_accepts_value_sample_objects_and_truncation_override() -> None:
    report = inspect_document(FIXTURES / "tiny.xml", collect_values=True)
    gui_report = parse_report(report.to_dict())
    assert gui_report is not None
    truncated = replace(report, values_truncated=True)
    assert render_config(
        gui_report,
        candidate_index=2,
        infer_types=True,
        value_samples=report.value_samples,
        values_truncated=True,
    ) == generate_config(truncated, candidate_index=2, infer_types=True)


def test_render_config_without_samples_leaves_every_type_as_string() -> None:
    report = inspect_document(FIXTURES / "tiny.xml")
    gui_report = parse_report(report.to_dict())
    assert gui_report is not None
    text = render_config(gui_report, candidate_index=2, infer_types=True)
    assert "type: string" not in text, "string is the default and is not written out"
    assert "#   id: no values sampled, left as string" in text
    assert "#   name: no values sampled, left as string" in text


def test_render_config_rejects_an_empty_report() -> None:
    report = inspect_document(FIXTURES / "tiny.xml")
    empty = replace(report, candidates=())
    with pytest.raises(InspectionError) as excinfo:
        render_config(empty)
    assert str(excinfo.value) == (
        f"no record candidate was found in {empty.source!r}: no path repeats at least "
        "twice with a child or an attribute; inspect the path table and write the "
        "record path by hand"
    )


@pytest.mark.parametrize("index", [0, -1, 99])
def test_render_config_rejects_an_out_of_range_candidate(index: int) -> None:
    report = inspect_document(FIXTURES / "tiny.xml")
    with pytest.raises(InspectionError) as excinfo:
        render_config(report, candidate_index=index)
    assert str(excinfo.value) == (
        f"candidate {index} does not exist; {report.source!r} has "
        f"{len(report.candidates)} candidate(s)"
    )


def test_render_config_rejects_a_candidate_with_missing_namespaces() -> None:
    report = inspect_document(FIXTURES / "tiny.xml")
    candidate = Candidate(
        path="p:item",
        depth=1,
        score=1.0,
        count=2,
        repeat_score=1.0,
        shape_consistency=1.0,
        attribute_names=(),
        child_tags=(),
        namespaces={},
    )
    broken = replace(report, candidates=(candidate,))
    with pytest.raises(InspectionError) as excinfo:
        render_config(broken)
    assert str(excinfo.value) == (
        "candidate 'p:item' uses namespace prefix(es) ['p'] that are bound to more than "
        "one URI along its own path; a single config cannot express that, so the record "
        "path has to be chosen by hand"
    )


@pytest.mark.parametrize(
    "values",
    [
        [],
        ["1", "2", "-3", "+4"],
        ["1.5", "2", "3e2", ".5", "1."],
        ["true", "FALSE", "yes"],
        ["0", "1"],
        ["2024-01-01", "2024-02-29"],
        ["2024-02-30"],
        ["1", "x"],
        ["nan", "inf"],
        ["1_000"],
        [str(number) for number in range(12)],
    ],
)
def test_infer_type_from_values_matches_the_cli_inference(values: list[str]) -> None:
    expected_type, expected_why = infer_field_type(values)
    actual_type, actual_why = infer_type_from_values(values)
    assert (actual_type, actual_why) == (expected_type.value, expected_why)


@pytest.mark.parametrize(
    "slot,expected",
    [
        ("@currency", "currency"),
        ("c:name", "name"),
        ("@c:name", "name"),
        ("name", "name"),
        ("@id", "id"),
    ],
)
def test_field_name_strips_the_attribute_marker_and_prefix(slot: str, expected: str) -> None:
    assert field_name(slot) == expected


def test_unique_field_name_avoids_collisions() -> None:
    taken: set[str] = set()
    assert unique_field_name("@name", taken) == "name"
    assert unique_field_name("name", taken) == "name_2"
    assert unique_field_name("c:name", taken) == "name_3"
    assert taken == {"name", "name_2", "name_3"}


def test_rendered_config_is_accepted_by_the_project_loader(tmp_path: Path) -> None:
    report = inspect_document(FIXTURES / "tiny.xml", collect_values=True)
    text = render_config(report, candidate_index=2, infer_types=True)
    target = tmp_path / "config.yaml"
    target.write_text(text, encoding="utf-8")
    loaded = load_config(target)
    assert loaded.record_path == report.candidates[1].path
    assert "id" in loaded.field_names and "name" in loaded.field_names


def test_candidate_config_imports_no_parser_or_field_layer() -> None:
    """The module is the parser-free half of WS4; keep it that way."""
    module = Path(__file__).resolve().parents[2] / "src/gigaxml/inspection/candidate_config.py"
    source = module.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = (
        "lxml",
        "gigaxml.parser",
        "gigaxml.fields",
        "gigaxml.config",
        "gigaxml.inspection.inference",
        "gigaxml.inspection.config_generator",
    )
    assert not [name for name in imported if name == "lxml" or name.startswith(forbidden)], imported
