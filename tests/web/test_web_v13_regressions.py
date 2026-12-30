"""Web API regressions from the v1.3 deep test report (D-1, D-5, D-6, D-7, D-8, D-9)."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from urllib.parse import urlsplit

from tests.web.conftest import ApiClient, product_config


def _http_request(
    base_url: str, method: str, path: str, *, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, object]]:
    parts = urlsplit(base_url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, json.loads(raw.decode("utf-8")) if raw else {}


# --- D-1: an output name that is one of the run's own artifacts is refused ---


def test_extract_refuses_an_output_name_that_is_the_rejection_log(
    client: ApiClient, fixtures_dir: Path, tmp_path: Path
) -> None:
    status, payload = client.post(
        "/api/extract",
        {
            "source": str(fixtures_dir / "tiny.xml"),
            "config": product_config(),
            "format": "jsonl",
            "on_error": "quarantine",
            "output_name": "rejected.jsonl",
            "out_dir": str(tmp_path / "out"),
        },
    )
    assert status == 400
    assert "conflicts" in payload["error"]


def test_extract_refuses_reserved_output_names_case_insensitively(
    client: ApiClient, fixtures_dir: Path, tmp_path: Path
) -> None:
    status, payload = client.post(
        "/api/extract",
        {
            "source": str(fixtures_dir / "tiny.xml"),
            "config": product_config(),
            "format": "jsonl",
            "output_name": "Rejected.JSONL",
            "out_dir": str(tmp_path / "out"),
        },
    )
    assert status == 400
    assert "conflicts" in payload["error"]


# --- D-5: an invalid UTF-8 saved config is listed and loadable as an error, not a 500 ---


def test_invalid_utf8_saved_config_is_an_error_not_a_500(
    client: ApiClient, state_dir: Path
) -> None:
    configs = state_dir / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    (configs / "badenc.yaml").write_bytes(
        b"record: /catalog/products/product\nfields:\n  id:\n    path: '@id'\n  name: \xff\xfe\n"
    )
    status, payload = client.get("/api/state")
    assert status == 200
    entry = next(item for item in payload["configs"] if item["name"] == "badenc")
    assert entry["error"]

    status, loaded = client.post("/api/configs/load", {"name": "badenc"})
    assert status == 200
    assert loaded["config"] is None
    assert "UTF-8" in loaded["error"]


# --- D-6: duplicate YAML keys are refused by parse ---


def test_parse_config_refuses_duplicate_yaml_keys(client: ApiClient) -> None:
    status, payload = client.post(
        "/api/configs/parse",
        {
            "text": (
                "record: /catalog/products/product\nfields:\n"
                "  id:\n    path: '@id'\n  id:\n    path: name\n"
            )
        },
    )
    assert status == 200
    assert payload["ok"] is False
    assert "duplicate key" in payload["error"]


# --- D-7: dotted and .yaml-suffixed config names map to their own files ---


def test_dotted_and_suffixed_config_names_save_load_and_delete_exactly(
    client: ApiClient, state_dir: Path
) -> None:
    config_a = {"record": "/x", "fields": {"a": {"path": "a"}}}
    config_ab = {"record": "/x", "fields": {"b": {"path": "b"}}}
    config_suffix = {"record": "/x", "fields": {"c": {"path": "c"}}}

    assert client.post("/api/configs", {"name": "a", "config": config_a})[0] == 200
    assert client.post("/api/configs", {"name": "a.b", "config": config_ab})[0] == 200
    assert client.post("/api/configs", {"name": "foo.yaml", "config": config_suffix})[0] == 200

    status, loaded_ab = client.post("/api/configs/load", {"name": "a.b"})
    assert status == 200
    assert loaded_ab["name"] == "a.b"
    assert "b" in loaded_ab["config"]["fields"]

    status, loaded_suffix = client.post("/api/configs/load", {"name": "foo.yaml"})
    assert status == 200
    assert loaded_suffix["name"] == "foo.yaml"
    assert "c" in loaded_suffix["config"]["fields"]

    assert client.post("/api/configs/delete", {"name": "a.b"})[0] == 200
    assert client.post("/api/configs/delete", {"name": "foo.yaml"})[0] == 200
    # Deleting a.b must not delete a; deleting foo.yaml must not leave foo.yaml.yaml behind.
    assert client.post("/api/configs/load", {"name": "a"})[0] == 200
    assert client.post("/api/configs/load", {"name": "a.b"})[0] == 404
    assert client.post("/api/configs/load", {"name": "foo.yaml"})[0] == 404
    assert not (state_dir / "configs" / "foo.yaml.yaml").exists()


# --- D-8: malformed HTTP inputs answer with JSON, never a dropped connection ---


def test_non_ascii_token_returns_401(client: ApiClient) -> None:
    status, payload = _http_request(
        client.base_url, "GET", "/api/state", headers={"X-GigaXML-Token": "é"}
    )
    assert status == 401
    assert payload["error"] == "unauthorized"

    status, payload = client.get("/api/state?token=%C3%A9", token=None)
    assert status == 401
    assert payload["error"] == "unauthorized"


def test_static_null_byte_path_returns_404(client: ApiClient) -> None:
    status, _body, _headers = client.raw_get("/%00", token=None)
    assert status == 404


def test_unsupported_http_methods_return_json_405(client: ApiClient) -> None:
    for method in ("PUT", "DELETE", "PATCH"):
        status, payload = client.request(method, "/api/state")
        assert status == 405
        assert payload["error"] == "method not allowed"


# --- D-9: boolean fields are not Python truthiness ---


def test_boolean_parameters_must_be_json_booleans(
    client: ApiClient, fixtures_dir: Path, tmp_path: Path
) -> None:
    status, payload = client.post(
        "/api/configs/generate",
        {
            "candidate": {
                "path": "/catalog/products/product",
                "attribute_names": ["@id"],
                "child_tags": ["name"],
            },
            "infer_types": "false",
        },
    )
    assert status == 400
    assert "infer_types" in payload["error"]

    status, payload = client.post(
        "/api/extract",
        {
            "source": str(fixtures_dir / "tiny.xml"),
            "config": product_config(),
            "resume": "false",
            "out_dir": str(tmp_path / "out"),
        },
    )
    assert status == 400
    assert "resume" in payload["error"]
