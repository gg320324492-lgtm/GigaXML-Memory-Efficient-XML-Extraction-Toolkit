"""The web workbench API, end to end over a real loopback server."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from gigaxml.web.server import Workbench
from tests.web.conftest import TOKEN, ApiClient, product_config, write_big_xml


def _fixture(fixtures_dir: Path, name: str) -> str:
    return str(fixtures_dir / name)


# -- auth and static files ---------------------------------------------------


def test_api_requires_the_token(client: ApiClient) -> None:
    status, payload = client.get("/api/state", token=None)
    assert status == 401
    assert payload["error"] == "unauthorized"

    status, _ = client.get("/api/state", token="wrong-token")
    assert status == 401

    status, _ = client.post("/api/open", {"path": "x.xml"}, token=None)
    assert status == 401

    status, payload = client.get("/api/state")
    assert status == 200
    assert "settings" in payload


def test_the_stream_requires_the_token_too(client: ApiClient, workbench: Workbench) -> None:
    job = workbench.jobs.start("inspect", ["inspect", "--help"])
    status, _, _ = client.raw_get(f"/api/jobs/{job.id}/stream", token=None)
    assert status == 401
    status, _, _ = client.raw_get(f"/api/jobs/{job.id}/stream", token="wrong")
    assert status == 401


def test_static_index_and_assets_are_served(client: ApiClient) -> None:
    status, body, headers = client.raw_get("/", token=None)
    assert status == 200
    assert b"<div id=root>" in body
    assert headers.get("Cache-Control") == "no-cache"

    status, body, headers = client.raw_get("/assets/app.js", token=None)
    assert status == 200
    assert b"console.log" in body
    assert "immutable" in headers.get("Cache-Control", "")
    assert "javascript" in headers.get("Content-Type", "")


def test_static_path_traversal_is_refused(client: ApiClient) -> None:
    status, _, _ = client.raw_get("/assets/%2e%2e/%2e%2e/server.py", token=None)
    assert status == 404
    status, _, _ = client.raw_get("/missing.js", token=None)
    assert status == 404


# -- documents ---------------------------------------------------------------


def test_open_accepts_a_document_and_remembers_it(client: ApiClient, fixtures_dir: Path) -> None:
    path = _fixture(fixtures_dir, "tiny.xml")
    status, payload = client.post("/api/open", {"path": path})
    assert status == 200
    assert payload["name"] == "tiny.xml"
    assert payload["exists"] is True
    assert payload["size_bytes"] > 0
    assert payload["path"] == str(Path(path).resolve())

    status, state = client.get("/api/state")
    assert status == 200
    assert [entry["name"] for entry in state["recent"]] == ["tiny.xml"]

    status, _ = client.post("/api/recent/remove", {"path": path})
    assert status == 200
    assert client.get("/api/state")[1]["recent"] == []


def test_open_refuses_what_is_not_a_document(client: ApiClient, tmp_path: Path) -> None:
    missing = tmp_path / "missing.xml"
    status, payload = client.post("/api/open", {"path": str(missing)})
    assert status == 400
    assert "not found" in payload["error"]

    text_file = tmp_path / "notes.txt"
    text_file.write_text("hello", encoding="utf-8")
    status, payload = client.post("/api/open", {"path": str(text_file)})
    assert status == 400
    assert ".xml" in payload["error"]

    directory = tmp_path / "folder.xml"
    directory.mkdir()
    status, payload = client.post("/api/open", {"path": str(directory)})
    assert status == 400
    assert "not a file" in payload["error"]

    status, payload = client.post("/api/open", {"path": "   "})
    assert status == 400


def test_state_shape(client: ApiClient) -> None:
    status, state = client.get("/api/state")
    assert status == 200
    assert state["version"]
    assert state["settings"] == {
        "batch_size": 1000,
        "format": "csv",
        "language": "en",
        "on_error": "abort",
        "theme": "system",
    }
    assert state["recent"] == []
    assert state["configs"] == []
    assert state["history"] == []


# -- settings ----------------------------------------------------------------


def test_settings_round_trip_and_validation(client: ApiClient, state_dir: Path) -> None:
    status, payload = client.post(
        "/api/settings",
        {
            "language": "zh",
            "theme": "dark",
            "batch_size": 500,
            "format": "jsonl",
            "on_error": "quarantine",
        },
    )
    assert status == 200
    assert payload["settings"]["language"] == "zh"
    assert payload["settings"]["theme"] == "dark"
    assert payload["settings"]["batch_size"] == 500
    assert (state_dir / "settings.json").is_file()

    status, payload = client.get("/api/settings")
    assert status == 200
    assert payload["settings"]["format"] == "jsonl"

    status, payload = client.post("/api/settings", {"batch_size": 0})
    assert status == 400
    status, payload = client.post("/api/settings", {"theme": "neon"})
    assert status == 400
    status, payload = client.post("/api/settings", {"nonsense": 1})
    assert status == 400


# -- configs -----------------------------------------------------------------


def test_config_save_load_delete(client: ApiClient, state_dir: Path) -> None:
    config = product_config()
    status, saved = client.post("/api/configs", {"name": "demo", "config": config})
    assert status == 200
    assert saved["name"] == "demo"
    assert (state_dir / "configs" / "demo.yaml").is_file()
    assert saved["config"]["version"] == 1
    assert saved["config"]["record"] == "/catalog/products/product"

    status, loaded = client.post("/api/configs/load", {"name": "demo"})
    assert status == 200
    assert loaded["config"] == saved["config"]
    assert "record: /catalog/products/product" in loaded["text"]

    status, state = client.get("/api/state")
    assert state["configs"] == [
        {"name": "demo", "record": "/catalog/products/product", "fields": 3, "error": None}
    ]

    status, _ = client.post("/api/configs/delete", {"name": "demo"})
    assert status == 200
    status, _ = client.post("/api/configs/load", {"name": "demo"})
    assert status == 404
    assert client.get("/api/state")[1]["configs"] == []


def test_config_names_cannot_escape_the_config_directory(client: ApiClient) -> None:
    for name in ("../evil", "a/b", "", "..", "bad:name"):
        status, payload = client.post("/api/configs", {"name": name, "config": product_config()})
        assert status == 400, name
        assert payload["error"]


def test_config_validation_refuses_unknown_keys_and_bad_types(client: ApiClient) -> None:
    status, payload = client.post(
        "/api/configs/validate",
        {"config": {"record": "/x", "fields": {"a": {"path": "a"}}, "typo": 1}},
    )
    assert status == 200
    assert payload["ok"] is False
    assert "typo" in payload["error"]

    status, payload = client.post(
        "/api/configs/validate",
        {"config": {"record": "/x", "fields": {"a": {"path": "a", "type": "text"}}}},
    )
    assert payload["ok"] is False
    assert "type" in payload["error"]

    status, payload = client.post(
        "/api/configs/validate",
        {"config": {"record": "/x", "fields": {"a": {"path": "a", "type": "int"}}}},
    )
    assert payload["ok"] is True
    assert payload["config"]["fields"]["a"]["type"] == "int"
    assert "record: /x" in payload["yaml"]


def test_config_parse_endpoint(client: ApiClient) -> None:
    status, payload = client.post(
        "/api/configs/parse", {"text": "record: /x\nfields:\n  a:\n    path: a\n"}
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["config"]["record"] == "/x"

    status, payload = client.post("/api/configs/parse", {"text": "record: /x\nfields: {}\n"})
    assert status == 200
    assert payload["ok"] is False


def test_config_generate_from_candidate(client: ApiClient) -> None:
    candidate = {
        "path": "/catalog/products/product",
        "attribute_names": ["@id", "@name"],
        "child_tags": ["name", "price"],
        "namespaces": {"c": "urn:example:catalog"},
    }
    status, payload = client.post("/api/configs/generate", {"candidate": candidate})
    assert status == 200
    assert payload["config"]["record"] == "/catalog/products/product"
    assert list(payload["config"]["fields"]) == ["id", "name", "name_2", "price"]
    assert payload["config"]["fields"]["name_2"] == {"path": "name"}
    assert payload["config"]["namespaces"] == {"c": "urn:example:catalog"}
    assert payload["warnings"] == []

    nested = {**candidate, "nested_inside": "/catalog/products"}
    status, payload = client.post("/api/configs/generate", {"candidate": nested})
    assert status == 200
    assert payload["warnings"]

    broken = {**candidate, "missing_namespaces": ["c"]}
    status, payload = client.post("/api/configs/generate", {"candidate": broken})
    assert status == 400
    assert "namespace" in payload["error"]


# -- inspect -----------------------------------------------------------------


def test_inspect_job_streams_and_reports_candidates(client: ApiClient, fixtures_dir: Path) -> None:
    status, started = client.post("/api/inspect", {"path": _fixture(fixtures_dir, "tiny.xml")})
    assert status == 200
    job_id = started["job_id"]

    events = client.stream(job_id)
    types = [event_type for event_type, _ in events]
    assert types[0] == "state"
    assert types[-1] == "done"
    assert events[-1][1]["state"] == "finished"
    assert events[-1][1]["ok"] is True

    status, snapshot = client.get(f"/api/jobs/{job_id}")
    assert status == 200
    assert snapshot["state"] == "finished"
    report = snapshot["report"]
    assert report["elements_seen"] > 0
    paths = [candidate["path"] for candidate in report["candidates"]]
    assert "/catalog/products/product" in paths
    assert report["paths"]

    status, listing = client.get("/api/jobs")
    assert status == 200
    assert any(job["id"] == job_id for job in listing["jobs"])


def test_inspect_replays_events_after_a_sequence_number(
    client: ApiClient, fixtures_dir: Path
) -> None:
    status, started = client.post("/api/inspect", {"path": _fixture(fixtures_dir, "tiny.xml")})
    assert status == 200
    job_id = started["job_id"]
    client.wait_job(job_id)
    all_events = client.stream(job_id)
    later = client.stream(job_id, after=1)
    assert later
    assert all(event_type != "state" for event_type, _ in later)
    assert later[-1][0] == "done"
    assert len(later) < len(all_events)


# -- extract -----------------------------------------------------------------


def test_extract_job_writes_output_report_and_history(
    client: ApiClient, workbench: Workbench, fixtures_dir: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "out"
    status, started = client.post(
        "/api/extract",
        {
            "source": _fixture(fixtures_dir, "tiny.xml"),
            "config": product_config(),
            "out_dir": str(out_dir),
            "format": "csv",
            "batch_size": 10,
            "total": 2,
        },
    )
    assert status == 200
    job_id = started["job_id"]
    assert started["output"] == str(out_dir / "tiny.csv")
    assert started["report_path"] == str(out_dir / "run-report.json")

    events = client.stream(job_id)
    assert events[-1][0] == "done"
    assert events[-1][1]["state"] == "finished"

    snapshot = client.get(f"/api/jobs/{job_id}")[1]
    assert snapshot["state"] == "finished"
    assert snapshot["ok"] is True
    assert snapshot["error"] is None
    report = snapshot["report"]
    assert report["status"] == "ok"
    assert report["rows"] == 2
    assert report["output_complete"] is True
    assert report["record_path"] == "/catalog/products/product"

    output = out_dir / "tiny.csv"
    assert output.is_file()
    lines = output.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "id,name,price"
    assert len(lines) == 3
    assert lines[1].startswith("1,Aurora Desk Lamp,49.90")

    job = workbench.jobs.get(job_id)
    assert job.temp_paths and not job.temp_paths[0].exists()

    status, state = client.get("/api/state")
    history = state["history"]
    assert len(history) == 1
    entry = history[0]
    assert entry["status"] == "ok"
    assert entry["rows"] == 2
    assert entry["source"] == str(Path(_fixture(fixtures_dir, "tiny.xml")).resolve())
    assert entry["output"] == str(output)
    assert entry["can_resume"] is False
    assert entry["config_text"]

    status, report_payload = client.post("/api/history/report", {"directory": str(out_dir)})
    assert status == 200
    assert report_payload["report"]["status"] == "ok"
    assert report_payload["report"]["rows"] == 2

    status, _ = client.post("/api/history/forget", {"directory": str(out_dir)})
    assert status == 200
    assert client.get("/api/state")[1]["history"] == []
    status, _ = client.post("/api/history/report", {"directory": str(out_dir)})
    assert status == 404


def test_extract_failure_reports_the_cli_message(
    client: ApiClient, fixtures_dir: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "out"
    status, started = client.post(
        "/api/extract",
        {
            "source": _fixture(fixtures_dir, "tiny.xml"),
            "config": {
                "record": "/catalog/products/product",
                "fields": {"name": {"path": "c:name"}},
            },
            "out_dir": str(out_dir),
            "format": "csv",
        },
    )
    assert status == 200
    job_id = started["job_id"]
    events = client.stream(job_id)
    assert events[-1][0] == "done"
    assert events[-1][1]["state"] == "failed"

    snapshot = client.get(f"/api/jobs/{job_id}")[1]
    assert snapshot["state"] == "failed"
    assert snapshot["ok"] is False
    assert snapshot["error"]
    assert not (out_dir / "tiny.csv").exists()


def test_extract_rejects_bad_requests(
    client: ApiClient, fixtures_dir: Path, tmp_path: Path
) -> None:
    source = _fixture(fixtures_dir, "tiny.xml")
    out_dir = str(tmp_path / "out")

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": product_config(),
            "out_dir": out_dir,
            "format": "csv",
            "resume": True,
        },
    )
    assert status == 400
    assert "checkpoint" in payload["error"]

    status, payload = client.post(
        "/api/extract",
        {"source": source, "config": product_config(), "out_dir": out_dir, "format": "xml"},
    )
    assert status == 400

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": product_config(),
            "out_dir": out_dir,
            "format": "csv",
            "output_name": "../escape.csv",
        },
    )
    assert status == 400

    status, payload = client.post(
        "/api/extract",
        {"source": str(tmp_path / "missing.xml"), "config": product_config(), "out_dir": out_dir},
    )
    assert status == 400

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": {"record": "/x", "fields": {}},
            "out_dir": out_dir,
        },
    )
    assert status == 400


def test_stop_cancels_a_running_job(client: ApiClient, tmp_path: Path) -> None:
    big = write_big_xml(tmp_path / "big.xml")
    out_dir = tmp_path / "out"
    status, started = client.post(
        "/api/extract",
        {
            "source": str(big),
            "config": {
                "record": "/root/item",
                "fields": {
                    "id": {"path": "@id"},
                    "name": {"path": "name"},
                    "qty": {"path": "qty", "type": "int"},
                },
            },
            "out_dir": str(out_dir),
            "format": "csv",
            "batch_size": 1,
        },
    )
    assert status == 200
    job_id = started["job_id"]

    status, stopped = client.post("/api/jobs/stop", {"job_id": job_id})
    assert status == 200
    assert stopped["state"] == "cancelled"

    snapshot = client.wait_job(job_id)
    assert snapshot["state"] == "cancelled"
    assert snapshot["active"] is False
    assert snapshot["error"] is None

    status, _ = client.post("/api/jobs/stop", {"job_id": "does-not-exist"})
    assert status == 404


def test_checkpoint_run_and_resume(client: ApiClient, fixtures_dir: Path, tmp_path: Path) -> None:
    source = _fixture(fixtures_dir, "tiny.xml")
    out_dir = tmp_path / "out"
    request = {
        "source": source,
        "config": product_config(),
        "out_dir": str(out_dir),
        "format": "csv",
        "batch_size": 10,
        "checkpoint_every": 1,
    }
    status, started = client.post("/api/extract", request)
    assert status == 200
    assert started["checkpointing"] is True
    snapshot = client.wait_job(started["job_id"])
    assert snapshot["state"] == "finished", snapshot["error"]
    report = snapshot["report"]
    assert report["status"] == "ok"
    assert report["checkpoint"]["complete"] is True
    assert len(report["checkpoint"]["parts"]) == 2
    parts_dir = out_dir / "tiny"
    assert (parts_dir / "checkpoint.json").is_file()

    status, resumed = client.post("/api/extract", {**request, "resume": True})
    assert status == 200
    snapshot = client.wait_job(resumed["job_id"])
    assert snapshot["state"] == "finished", snapshot["error"]
    resumed_report = snapshot["report"]
    assert resumed_report["status"] == "ok"
    assert resumed_report["checkpoint"]["resumed_from"] == 2
    assert resumed_report["checkpoint"]["complete"] is True

    history = client.get("/api/state")[1]["history"]
    assert len(history) == 1
    assert history[0]["checkpoint_every"] == 1
    assert history[0]["can_resume"] is False


def test_interrupted_checkpoint_is_resumable_from_history(
    client: ApiClient, tmp_path: Path
) -> None:
    big = write_big_xml(tmp_path / "big.xml", count=20_000)
    out_dir = tmp_path / "out"
    request = {
        "source": str(big),
        "config": {
            "record": "/root/item",
            "fields": {
                "id": {"path": "@id"},
                "name": {"path": "name"},
                "qty": {"path": "qty", "type": "int"},
            },
        },
        "out_dir": str(out_dir),
        "format": "csv",
        "batch_size": 1,
        "checkpoint_every": 100,
    }
    status, started = client.post("/api/extract", request)
    assert status == 200
    parts_dir = out_dir / "big"
    deadline = time.time() + 20
    while time.time() < deadline and not (parts_dir / "checkpoint.json").is_file():
        time.sleep(0.05)
    assert (parts_dir / "checkpoint.json").is_file()

    status, _ = client.post("/api/jobs/stop", {"job_id": started["job_id"]})
    assert status == 200
    snapshot = client.wait_job(started["job_id"])
    assert snapshot["state"] == "cancelled"

    history = client.get("/api/state")[1]["history"]
    assert len(history) == 1
    entry = history[0]
    assert entry["can_resume"] is True
    assert entry["checkpoint_directory"] == str(parts_dir)
    assert entry["checkpoint_every"] == 100
    assert entry["has_report"] is False

    status, config = client.post("/api/history/config", {"directory": entry["directory"]})
    assert status == 200
    assert config["config"]["record"] == "/root/item"

    status, resumed = client.post("/api/extract", {**request, "resume": True})
    assert status == 200
    snapshot = client.wait_job(resumed["job_id"], timeout=60)
    assert snapshot["state"] == "finished", snapshot["error"]
    report = snapshot["report"]
    assert report["status"] == "ok"
    assert report["checkpoint"]["complete"] is True
    assert report["checkpoint"]["resumed_from"] >= 100
    assert report["checkpoint"]["rows_this_run"] + report["checkpoint"]["resumed_from"] == 20_000

    history = client.get("/api/state")[1]["history"]
    assert len(history) == 1
    assert history[0]["status"] == "ok"
    assert history[0]["rows_total"] == 20_000
    assert history[0]["can_resume"] is False


# -- preview -----------------------------------------------------------------


def test_sample_preview_returns_rows(client: ApiClient, fixtures_dir: Path) -> None:
    status, payload = client.post(
        "/api/sample",
        {
            "source": _fixture(fixtures_dir, "tiny.xml"),
            "config": product_config(),
            "limit": 2,
        },
    )
    assert status == 200
    assert payload["headers"] == ["id", "name", "price"]
    assert payload["rows"] == [
        ["1", "Aurora Desk Lamp", "49.90"],
        ["2", "Pulse Audio Suite", "129.00"],
    ]
    assert payload["written"] == 2
    assert payload["rejected"] == 0
    assert payload["rejected_rows"] == []


def test_sample_quarantine_reports_rejected_rows(client: ApiClient, fixtures_dir: Path) -> None:
    status, payload = client.post(
        "/api/sample",
        {
            "source": _fixture(fixtures_dir, "tiny.xml"),
            "config": {
                "record": "/catalog/products/product",
                "on_error": "quarantine",
                "fields": {"name": {"path": "name", "type": "int"}},
            },
            "limit": 2,
        },
    )
    assert status == 200
    assert payload["written"] == 0
    assert payload["rejected"] == 2
    assert len(payload["rejected_rows"]) == 2
    assert payload["rejected_rows"][0]["error"] == "FieldTypeError"


def test_sample_rejects_bad_requests(client: ApiClient, fixtures_dir: Path) -> None:
    source = _fixture(fixtures_dir, "tiny.xml")
    status, _ = client.post(
        "/api/sample", {"source": source, "config": product_config(), "limit": 0}
    )
    assert status == 400
    status, _ = client.post(
        "/api/sample", {"source": source, "config": {"record": "/x", "fields": {}}, "limit": 5}
    )
    assert status == 400
    status, _ = client.post(
        "/api/sample",
        {"source": str(Path(source).with_name("nope.xml")), "config": product_config(), "limit": 5},
    )
    assert status == 400


# -- misc --------------------------------------------------------------------


def test_unknown_api_route_is_404(client: ApiClient) -> None:
    status, _ = client.get("/api/nope")
    assert status == 404
    status, _ = client.post("/api/nope", {})
    assert status == 404


def test_invalid_json_body_is_400(client: ApiClient) -> None:
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        client.base_url + "/api/open",
        data=b"{not json",
        method="POST",
        headers={"Content-Type": "application/json", "X-GigaXML-Token": TOKEN},
    )
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(request, timeout=10)
    assert caught.value.code == 400
    payload = json.loads(caught.value.read().decode("utf-8"))
    assert "JSON" in payload["error"]


def test_config_generate_can_infer_types_from_a_sample(
    client: ApiClient, fixtures_dir: Path
) -> None:
    from gigaxml.inspect import inspect_document

    source = fixtures_dir / "tiny.xml"
    report = inspect_document(source)
    product = next(c for c in report.candidates if c.path == "/catalog/products/product")
    candidate = product.to_dict()
    paths = [entry.to_dict() for entry in report.paths]

    status, payload = client.post(
        "/api/configs/generate",
        {
            "candidate": candidate,
            "paths": paths,
            "infer_types": True,
            "source": str(source),
        },
    )
    assert status == 200
    fields = payload["config"]["fields"]
    assert fields["price"]["type"] == "float"
    assert fields["id"]["type"] == "int"
    assert any("container" in warning for warning in payload["warnings"]), payload["warnings"]

    status, payload = client.post("/api/configs/generate", {"candidate": candidate, "paths": paths})
    assert status == 200
    assert "type" not in payload["config"]["fields"]["price"], "inference is opt-in"

    status, payload = client.post(
        "/api/configs/generate", {"candidate": candidate, "infer_types": True}
    )
    assert status == 400
    assert "source" in payload["error"]
