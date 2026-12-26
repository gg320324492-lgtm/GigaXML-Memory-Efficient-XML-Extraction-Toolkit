"""Unit tests for the workspace rules: configs, temp-file guards, output names, RSS."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from gigaxml.web.jobs import process_rss_mb
from gigaxml.web.workspace import (
    ApiError,
    ConfigValidationError,
    Workspace,
    config_from_candidate,
    make_temp_config,
    make_temp_dir,
    normalize_config,
    parse_config_text,
    remove_temp_dir,
    remove_temp_file,
    render_config_yaml,
)


def test_temp_file_guard_refuses_foreign_paths(tmp_path: Path) -> None:
    foreign = tmp_path / "important.txt"
    foreign.write_text("keep me", encoding="utf-8")
    assert remove_temp_file(foreign) is False
    assert foreign.is_file()

    ours = make_temp_config("record: /x\n")
    assert ours.name.startswith("gigaxml-webui-")
    assert ours.read_text(encoding="utf-8") == "record: /x\n"
    assert remove_temp_file(ours) is True
    assert not ours.exists()
    assert remove_temp_file(ours) is False


def test_temp_dir_guard_refuses_foreign_paths(tmp_path: Path) -> None:
    foreign = tmp_path / "keep"
    foreign.mkdir()
    (foreign / "file.txt").write_text("x", encoding="utf-8")
    assert remove_temp_dir(foreign) is False
    assert foreign.is_dir()

    ours = make_temp_dir()
    assert ours.name.startswith("gigaxml-webui-")
    (ours / "sample.csv").write_text("a\n", encoding="utf-8")
    assert remove_temp_dir(ours) is True
    assert not ours.exists()


def test_normalize_config_adds_version_and_keeps_order() -> None:
    normalized = normalize_config(
        {
            "record": "/catalog/products/product",
            "on_error": "quarantine",
            "fields": {
                "id": {"path": "@id", "required": True},
                "price": {"path": "price", "type": "decimal"},
            },
        }
    )
    assert list(normalized) == ["version", "record", "on_error", "fields"]
    assert normalized["version"] == 1
    assert list(normalized["fields"]) == ["id", "price"]
    assert normalized["fields"]["id"] == {"path": "@id", "required": True}
    assert normalized["fields"]["price"] == {"path": "price", "type": "decimal"}


@pytest.mark.parametrize(
    "payload",
    [
        {"record": "/x", "fields": {}},
        {"record": "", "fields": {"a": {"path": "a"}}},
        {"record": "/x", "fields": {"a": {"path": "a"}}, "extra": 1},
        {"record": "/x", "fields": {"a": {"path": "a", "type": "text"}}},
        {"record": "/x", "fields": {"a": {"path": "a", "required": "yes"}}},
        {"record": "/x", "fields": {"a": {"path": "a"}}, "on_error": "skip"},
        {"record": "/x", "fields": {"a": {"path": "a"}}, "version": 2},
        {"record": "/x", "fields": {"a": {"path": "a"}}, "version": True},
        {"record": "/x", "fields": {"a": {"path": "a", "bogus": 1}}},
    ],
)
def test_normalize_config_refuses_bad_shapes(payload: dict[str, object]) -> None:
    with pytest.raises(ConfigValidationError):
        normalize_config(payload)


def test_yaml_round_trip() -> None:
    config = normalize_config(
        {
            "record": "/catalog/products/product",
            "namespaces": {"c": "urn:example:catalog"},
            "fields": {"id": {"path": "@id"}, "name": {"path": "c:name", "type": "string"}},
        }
    )
    text = render_config_yaml(config)
    assert "record: /catalog/products/product" in text
    assert parse_config_text(text) == config
    with pytest.raises(ConfigValidationError):
        parse_config_text("record: [unclosed")
    with pytest.raises(ConfigValidationError):
        parse_config_text("")


def test_config_from_candidate_matches_the_cli_rule() -> None:
    config, warnings = config_from_candidate(
        {
            "path": "/catalog/products/product",
            "attribute_names": ["@id", "@name"],
            "child_tags": ["name", "price"],
            "namespaces": {"c": "urn:example:catalog"},
        }
    )
    assert warnings == []
    assert config["record"] == "/catalog/products/product"
    assert list(config["fields"]) == ["id", "name", "name_2", "price"]
    assert config["fields"]["name_2"] == {"path": "name"}
    assert config["namespaces"] == {"c": "urn:example:catalog"}


def test_config_from_candidate_refuses_unexpressible_namespaces() -> None:
    with pytest.raises(ConfigValidationError):
        config_from_candidate(
            {
                "path": "/catalog/products/product",
                "attribute_names": [],
                "child_tags": ["c:name"],
                "missing_namespaces": ["c"],
            }
        )


def test_output_name_defaults_and_validation(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path / "state")
    source = tmp_path / "catalog.xml.gz"
    assert workspace.output_name(None, source, "csv", checkpointing=False) == "catalog.csv"
    assert workspace.output_name("", source, "jsonl", checkpointing=False) == "catalog.jsonl"
    assert workspace.output_name("report", source, "csv", checkpointing=False) == "report.csv"
    assert workspace.output_name("report.csv", source, "csv", checkpointing=False) == "report.csv"
    assert workspace.output_name(None, source, "csv", checkpointing=True) == "catalog"
    for bad in ("../escape.csv", "sub/file.csv", "..", "a\\b.csv"):
        with pytest.raises(ApiError):
            workspace.output_name(bad, source, "csv", checkpointing=False)


def test_process_rss_mb_reads_this_process() -> None:
    rss = process_rss_mb(os.getpid())
    assert rss is not None
    assert rss > 0
    assert process_rss_mb(0) is None
    assert process_rss_mb(-1) is None
