"""Coverage for the web workbench's error, fallback and entry-point branches.

The end-to-end tests in ``test_web_server.py`` and ``test_web_workspace.py`` drive the
happy paths. The branches here are the ones a user reaches only when something is wrong
or when the platform differs: malformed requests, unreadable files, the Windows/Linux/ps
memory readers, the job manager's failure paths and the ``gigaxml-web`` entry point.
They are kept together so the main tests stay readable.
"""

from __future__ import annotations

import http.client
import json
import pathlib
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from gigaxml.gui.cli_process import RunResult
from gigaxml.gui.job_history import HistoryEntry
from gigaxml.gui.progress import Progress
from gigaxml.gui.run_state import RunState
from gigaxml.gui.saved_configs import SavedConfig
from gigaxml.web import jobs as jobs_module
from gigaxml.web import server as server_module
from gigaxml.web.jobs import Job, JobManager, failure_message, process_rss_mb
from gigaxml.web.server import MAX_BODY_BYTES, Workbench, default_static_dir
from gigaxml.web.workspace import (
    ApiError,
    ConfigValidationError,
    Workspace,
    _document_stem,
    config_from_candidate,
    make_temp_config,
    make_temp_dir,
    normalize_config,
    parse_config_text,
    remove_temp_dir,
    remove_temp_file,
)
from tests.web.conftest import TOKEN, ApiClient, product_config


def _raise_os_error(*_args: object, **_kwargs: object) -> object:
    raise OSError("no")


def _raise_runtime_error(*_args: object, **_kwargs: object) -> object:
    raise RuntimeError("boom")


# -- workspace: temporary helpers and config validation ----------------------


def test_temp_helpers_refuse_none_and_report_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert remove_temp_file(None) is False
    assert remove_temp_dir(None) is False

    temp_file = make_temp_config("record: /x\n")
    original_unlink = pathlib.Path.unlink

    def failing_unlink(self: pathlib.Path, *args: object, **kwargs: object) -> None:
        if self == temp_file:
            raise OSError("locked")
        original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "unlink", failing_unlink)
    assert remove_temp_file(temp_file) is False
    monkeypatch.setattr(pathlib.Path, "unlink", original_unlink)
    temp_file.unlink(missing_ok=True)

    temp_dir = make_temp_dir()
    assert remove_temp_dir(temp_file) is False
    assert remove_temp_dir(temp_dir) is True


def test_normalize_config_and_parse_config_text_error_branches() -> None:
    with pytest.raises(ConfigValidationError, match="mapping"):
        normalize_config([])
    with pytest.raises(ConfigValidationError, match="prefixes must be strings"):
        normalize_config(
            {"record": "/x", "namespaces": {1: "urn:x"}, "fields": {"a": {"path": "a"}}}
        )
    with pytest.raises(ConfigValidationError, match="non-empty URI"):
        normalize_config(
            {"record": "/x", "namespaces": {"c": "  "}, "fields": {"a": {"path": "a"}}}
        )
    with pytest.raises(ConfigValidationError, match="fields is required"):
        normalize_config({"record": "/x"})
    with pytest.raises(ConfigValidationError, match="field names must be non-empty"):
        normalize_config({"record": "/x", "fields": {1: {"path": "a"}}})

    with_schema = normalize_config(
        {"record": "/x", "fields": {"a": {"path": "a"}}, "schema": "schema.xsd"}
    )
    assert with_schema["schema"] == "schema.xsd"

    with pytest.raises(ConfigValidationError, match="config is empty"):
        parse_config_text("null")
    with pytest.raises(ConfigValidationError, match="mapping"):
        parse_config_text("[]")


def test_config_from_candidate_edge_cases() -> None:
    with pytest.raises(ConfigValidationError, match="must be lists"):
        config_from_candidate({"path": "/x", "attribute_names": "not-a-list", "child_tags": []})
    config, warnings = config_from_candidate(
        {"path": "/x", "attribute_names": ["", "  ", "@id"], "child_tags": []}
    )
    assert warnings == []
    assert list(config["fields"]) == ["id"]
    assert _document_stem(Path("archive.tar")) == "archive"


# -- workspace: output paths, saved configs, settings and history ------------


def test_workspace_validation_error_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path / "state")
    source = tmp_path / "catalog.xml"
    source.write_text("<catalog/>", encoding="utf-8")

    with pytest.raises(ApiError):
        workspace.remove_recent("")
    with pytest.raises(ApiError):
        workspace.validate_out_dir("")

    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("x", encoding="utf-8")
    with pytest.raises(ApiError, match="not a directory"):
        workspace.validate_out_dir(str(not_a_dir))
    with pytest.raises(ApiError, match="cannot create"):
        workspace.validate_out_dir(str(not_a_dir / "sub"))

    with pytest.raises(ApiError, match="output_name must be a string"):
        workspace.output_name(123, source, "csv", checkpointing=False)
    assert workspace.output_name("parts", source, "csv", checkpointing=True) == "parts"

    with pytest.raises(ApiError):
        workspace.load_config("../bad")
    with pytest.raises(ApiError):
        workspace.delete_config("../bad")

    workspace.save_config("good", {"record": "/x", "fields": {"a": {"path": "a"}}})
    original_read = SavedConfig.read

    def failing_read(_self: SavedConfig) -> str:
        raise OSError("gone")

    monkeypatch.setattr(SavedConfig, "read", failing_read)
    with pytest.raises(ApiError, match="could not read"):
        workspace.load_config("good")
    monkeypatch.setattr(SavedConfig, "read", original_read)

    configs_dir = workspace.configs.directory
    configs_dir.mkdir(parents=True, exist_ok=True)
    (configs_dir / "broken.yaml").write_text("record: [unclosed", encoding="utf-8")
    loaded = workspace.load_config("broken")
    assert loaded["config"] is None
    assert loaded["error"]
    listed = {entry["name"]: entry for entry in workspace.list_configs()}
    assert listed["broken"]["error"]

    with pytest.raises(ApiError, match="settings must be a mapping"):
        workspace.update_settings("not-a-mapping")
    with pytest.raises(ApiError, match="format must be one of"):
        workspace.update_settings({"format": "xml"})
    with pytest.raises(ApiError, match="language must be one of"):
        workspace.update_settings({"language": "fr"})
    with pytest.raises(ApiError, match="on_error must be one of"):
        workspace.update_settings({"on_error": "skip"})


def test_workspace_history_error_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = Workspace(tmp_path / "state")
    with pytest.raises(ApiError):
        workspace.history_report("")
    with pytest.raises(ApiError, match="not in the run history"):
        workspace.history_report(str(tmp_path / "unknown"))

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    workspace.note_history(run_dir / "out.csv", checkpointing=False)
    with pytest.raises(ApiError, match="no run report"):
        workspace.history_report(str(run_dir))

    report_path = run_dir / "run-report.json"
    report_path.write_text("{not json", encoding="utf-8")
    result = workspace.history_report(str(run_dir))
    assert result["report"] is None
    assert result["error"]

    report_path.write_text("[]", encoding="utf-8")
    result = workspace.history_report(str(run_dir))
    assert result["report"] is None
    assert "not a JSON object" in result["error"]

    original_read_text = pathlib.Path.read_text

    def failing_read_text(self: pathlib.Path, *args: object, **kwargs: object) -> str:
        if self == report_path:
            raise OSError("locked")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", failing_read_text)
    with pytest.raises(ApiError, match="could not read"):
        workspace.history_report(str(run_dir))
    monkeypatch.setattr(pathlib.Path, "read_text", original_read_text)

    # _rows_total: invalid report, rows_this_run fallback, and parts sum.
    entry = HistoryEntry(
        report_path=report_path,
        directory=run_dir,
        checkpoint_directory=run_dir,
        rows=7,
    )
    assert workspace._rows_total(entry) == 7
    report_path.write_text(json.dumps({"checkpoint": {"rows_this_run": 42}}), encoding="utf-8")
    assert workspace._rows_total(entry) == 42
    report_path.write_text(
        json.dumps({"checkpoint": {"parts": [{"rows": 3}, {"rows": 4}]}}), encoding="utf-8"
    )
    assert workspace._rows_total(entry) == 7
    report_path.write_text(json.dumps({"checkpoint": {"parts": "bad"}}), encoding="utf-8")
    assert workspace._rows_total(entry) == 7


# -- jobs: platform readers and failure paths --------------------------------


def test_linux_and_ps_memory_readers(monkeypatch: pytest.MonkeyPatch) -> None:
    original_read_text = pathlib.Path.read_text

    def fake_status(self: pathlib.Path, *args: object, **kwargs: object) -> str:
        if "proc" in str(self).lower() and self.name == "status":
            return "Name:\tpython\nVmRSS:\t  2048 kB\n"
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", fake_status)
    assert jobs_module._linux_rss_mb(123) == pytest.approx(2.0)
    monkeypatch.setattr(pathlib.Path, "read_text", _raise_os_error)
    assert jobs_module._linux_rss_mb(123) is None
    monkeypatch.setattr(pathlib.Path, "read_text", lambda *_a, **_k: "Name:\tpython\n")
    assert jobs_module._linux_rss_mb(123) is None
    monkeypatch.setattr(pathlib.Path, "read_text", original_read_text)

    def fake_run(stdout: str) -> object:
        return subprocess.CompletedProcess(["ps"], 0, stdout=stdout, stderr="")

    monkeypatch.setattr(jobs_module.subprocess, "run", lambda *_a, **_k: fake_run("2048\n"))
    assert jobs_module._ps_rss_mb(123) == pytest.approx(2.0)
    monkeypatch.setattr(jobs_module.subprocess, "run", lambda *_a, **_k: fake_run(""))
    assert jobs_module._ps_rss_mb(123) is None
    monkeypatch.setattr(jobs_module.subprocess, "run", lambda *_a, **_k: fake_run("abc\n"))
    assert jobs_module._ps_rss_mb(123) is None
    monkeypatch.setattr(jobs_module.subprocess, "run", _raise_os_error)
    assert jobs_module._ps_rss_mb(123) is None

    monkeypatch.setattr(pathlib.Path, "read_text", lambda *_a, **_k: "12 34 not-a-pid")
    assert jobs_module._linux_children(123) == [12, 34]
    monkeypatch.setattr(pathlib.Path, "read_text", _raise_os_error)
    assert jobs_module._linux_children(123) == []
    monkeypatch.setattr(pathlib.Path, "read_text", original_read_text)

    tree = "1 0 100\n2 1 200\n3 1 300\n4 2 50\n"
    monkeypatch.setattr(jobs_module.subprocess, "run", lambda *_a, **_k: fake_run(tree))
    assert jobs_module._ps_tree_rss_mb(1) == pytest.approx(650 / 1024)
    monkeypatch.setattr(jobs_module.subprocess, "run", lambda *_a, **_k: fake_run(""))
    assert jobs_module._ps_tree_rss_mb(1) is None
    monkeypatch.setattr(jobs_module.subprocess, "run", _raise_os_error)
    assert jobs_module._ps_tree_rss_mb(1) is None


def test_process_rss_mb_platform_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs_module.sys, "platform", "linux")
    monkeypatch.setattr(jobs_module, "_linux_rss_mb", lambda pid: 10.0 if pid == 1 else 5.0)
    monkeypatch.setattr(jobs_module, "_linux_children", lambda pid: [2] if pid == 1 else [])
    assert process_rss_mb(1) == pytest.approx(15.0)

    monkeypatch.setattr(jobs_module.sys, "platform", "darwin")
    monkeypatch.setattr(jobs_module, "_ps_tree_rss_mb", lambda _pid: 3.5)
    assert process_rss_mb(1) == pytest.approx(3.5)

    monkeypatch.setattr(jobs_module.sys, "platform", "win32")
    monkeypatch.setattr(jobs_module, "_windows_children", _raise_runtime_error)
    assert process_rss_mb(1) is None


def test_windows_memory_helpers_report_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeKernel32:
        def __init__(self, open_result: int, snapshot: int) -> None:
            self.OpenProcess = lambda *_a, **_k: open_result
            self.CloseHandle = lambda *_a, **_k: None
            self.CreateToolhelp32Snapshot = lambda *_a, **_k: snapshot
            self.Process32FirstW = lambda *_a, **_k: 0
            self.Process32NextW = lambda *_a, **_k: 0

    class _FakePsapi:
        def __init__(self, result: int) -> None:
            self.GetProcessMemoryInfo = lambda *_a, **_k: result

    class _FakeWindll:
        def __init__(self, kernel32: _FakeKernel32, psapi: _FakePsapi) -> None:
            self.kernel32 = kernel32
            self.psapi = psapi

    monkeypatch.setattr(
        jobs_module.ctypes,
        "windll",
        _FakeWindll(_FakeKernel32(0, 0), _FakePsapi(0)),
        raising=False,
    )
    assert jobs_module._windows_rss_mb(1) is None
    assert jobs_module._windows_children() == {}

    monkeypatch.setattr(
        jobs_module.ctypes,
        "windll",
        _FakeWindll(_FakeKernel32(1, 0), _FakePsapi(0)),
        raising=False,
    )
    assert jobs_module._windows_rss_mb(1) is None


def test_job_helpers_and_failure_messages(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert jobs_module._read_json(missing) is None
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{not json", encoding="utf-8")
    assert jobs_module._read_json(invalid) is None
    not_object = tmp_path / "list.json"
    not_object.write_text("[]", encoding="utf-8")
    assert jobs_module._read_json(not_object) is None
    valid = tmp_path / "valid.json"
    valid.write_text('{"rows": 2}', encoding="utf-8")
    assert jobs_module._read_json(valid) == {"rows": 2}

    run = RunResult(exit_code=1, stderr_lines=["first", "second"])
    assert failure_message(run, {"error": {"message": " from report "}}) == "from report"
    assert failure_message(run, {"error": {"message": "  "}}) == "first\nsecond"
    assert failure_message(RunResult(exit_code=3), None) == "the CLI exited with code 3"


def test_job_manager_failure_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class _FailingProcess:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs
            self.state = RunState.IDLE
            self.pid = None

        def start(self) -> None:
            raise OSError("cannot start")

        def kill(self) -> None:
            pass

    monkeypatch.setattr(jobs_module, "CliProcess", _FailingProcess)
    manager = JobManager()
    job = manager.start("inspect", ["inspect", "--help"])
    assert job.error == "cannot start"
    assert job.is_done

    monkeypatch.undo()

    manager = JobManager()
    report_path = tmp_path / "run-report.json"
    report_path.write_text(
        json.dumps(
            {
                "error": {"message": "from report"},
                "elapsed_seconds": 1.5,
                "peak_rss_mb": 12.0,
            }
        ),
        encoding="utf-8",
    )
    finished = Job("finished", "extract", [], report_path=report_path)
    manager._finish(
        finished,
        RunResult(exit_code=1, stderr_lines=["ignored"]),
        report_from_stdout=False,
    )
    assert finished.error == "from report"
    assert finished.is_done

    def exploding_finish(_job: Job) -> None:
        raise RuntimeError("callback failed")

    callback_job = Job("callback", "extract", [], on_finish=exploding_finish)
    manager._finish(
        callback_job,
        RunResult(exit_code=1, stderr_lines=["boom"]),
        report_from_stdout=False,
    )
    assert callback_job.error == "boom"

    # Pruning removes finished jobs and stops at an active one.
    manager = JobManager(max_jobs=1)
    old = Job("old", "x", [])
    old.state = RunState.FINISHED
    new = Job("new", "x", [])
    manager._jobs = {"old": old, "new": new}
    manager._order = ["old", "new"]
    manager._prune_locked()
    assert list(manager._jobs) == ["new"]

    active = Job("active", "x", [])
    active.state = RunState.RUNNING
    manager._jobs = {"active": active, "new": new}
    manager._order = ["active", "new"]
    manager._prune_locked()
    assert "active" in manager._jobs

    # Sampling stops immediately for a finished job, and records one point otherwise.
    done_job = Job("done", "x", [])
    done_job._done = True
    manager._sample_memory(done_job)

    class _Process:
        pid = 123

    sampled = Job("sampled", "x", [])
    sampled.started_at = time.time()
    sampled.process = _Process()  # type: ignore[assignment]
    sampled.stop_sampler.set()
    monkeypatch.setattr(jobs_module, "process_rss_mb", lambda _pid: 12.5)
    manager._sample_memory(sampled)
    assert sampled.mem and sampled.mem[0]["rss_mb"] == 12.5

    # stop() is a no-op for a job with no process, and shutdown tolerates a missing child.
    idle = Job("idle", "x", [])
    manager._jobs = {"idle": idle}
    manager._order = ["idle"]
    assert manager.stop("idle") is idle
    manager.shutdown()

    class _ExplodingProcess:
        state = RunState.RUNNING

        def kill(self) -> None:
            raise RuntimeError("cannot kill")

    exploding = Job("exploding", "x", [])
    exploding.process = _ExplodingProcess()  # type: ignore[assignment]
    manager._jobs = {"exploding": exploding}
    manager._order = ["exploding"]
    manager.shutdown()


def test_job_snapshot_with_progress() -> None:
    job = Job("snap", "extract", [], total=10)
    job.started_at = time.time() - 1.0
    job.state = RunState.RUNNING
    job.progress = Progress(records=5, rows=5, rejected=0, elapsed_seconds=1.0)
    snapshot = job.snapshot()
    assert snapshot["fraction"] == pytest.approx(0.5)
    assert snapshot["eta_seconds"] == pytest.approx(1.0)
    assert snapshot["progress"]["throughput"] == pytest.approx(5.0)


# -- server: API validation, static files, SSE and entry point ---------------


def test_default_static_dir_honours_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GIGAXML_WEB_STATIC", str(tmp_path))
    assert default_static_dir() == tmp_path


def test_server_read_json_errors(tmp_path: Path) -> None:
    assert server_module._read_json(tmp_path / "missing.json") is None
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{not json", encoding="utf-8")
    assert server_module._read_json(invalid) is None
    not_object = tmp_path / "list.json"
    not_object.write_text("[]", encoding="utf-8")
    assert server_module._read_json(not_object) is None
    valid = tmp_path / "valid.json"
    valid.write_text('{"ok": true}', encoding="utf-8")
    assert server_module._read_json(valid) == {"ok": True}


def test_api_validation_error_branches(
    client: ApiClient, workbench: Workbench, fixtures_dir: Path, tmp_path: Path
) -> None:
    source = str(fixtures_dir / "tiny.xml")
    out_dir = str(tmp_path / "out")

    with pytest.raises(ApiError) as caught:
        workbench.handle_api("PUT", "/api/state", {})
    assert caught.value.status == 405

    status, _payload = client.get("/api/jobs/")
    assert status == 404
    status, _payload = client.get("/api/jobs/a/b")
    assert status == 404
    status, payload = client.get("/api/jobs/does-not-exist")
    assert status == 404
    assert payload["error"] == "job not found"

    status, payload = client.post("/api/configs/parse", {})
    assert status == 200
    assert payload["ok"] is False
    assert "text is required" in payload["error"]

    status, payload = client.post(
        "/api/sample",
        {
            "source": source,
            "config": {
                "record": "/catalog/products/product",
                "fields": {"price": {"path": "price", "type": "int"}},
            },
            "limit": 2,
        },
    )
    assert status == 400
    assert payload["error"]

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": product_config(),
            "out_dir": out_dir,
            "on_error": "skip",
        },
    )
    assert status == 400
    assert "on_error" in payload["error"]

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": product_config(),
            "out_dir": out_dir,
            "batch_size": 0,
        },
    )
    assert status == 400
    assert "batch_size" in payload["error"]

    status, payload = client.post(
        "/api/extract",
        {
            "source": source,
            "config": product_config(),
            "out_dir": out_dir,
            "checkpoint_every": 0,
        },
    )
    assert status == 400
    assert "checkpoint_every" in payload["error"]

    status, payload = client.post("/api/jobs/stop", {})
    assert status == 400
    assert "job_id" in payload["error"]

    status, _payload = client.post("/api/history/config", {})
    assert status == 400
    status, _payload = client.post("/api/history/config", {"directory": str(tmp_path / "nope")})
    assert status == 404


def test_history_config_fallbacks(
    client: ApiClient, workbench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "run-report.json").write_text(
        json.dumps({"status": "ok", "rows": 1}), encoding="utf-8"
    )
    workbench.workspace.note_history(run_dir / "out.csv", checkpointing=False)

    status, payload = client.post("/api/history/config", {"directory": str(run_dir)})
    assert status == 404
    assert "not available" in payload["error"]

    config_path = tmp_path / "config.yaml"
    config_path.write_text("record: /x\nfields:\n  a:\n    path: a\n", encoding="utf-8")
    workbench.workspace.note_history(run_dir / "out.csv", checkpointing=False, config=config_path)
    status, payload = client.post("/api/history/config", {"directory": str(run_dir)})
    assert status == 200
    assert payload["config"]["record"] == "/x"

    original_read_text = pathlib.Path.read_text

    def failing_read_text(self: pathlib.Path, *args: object, **kwargs: object) -> str:
        if self == config_path:
            raise OSError("locked")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", failing_read_text)
    status, payload = client.post("/api/history/config", {"directory": str(run_dir)})
    assert status == 404
    assert "could not read" in payload["error"]
    monkeypatch.setattr(pathlib.Path, "read_text", original_read_text)

    config_path.write_text("record: [unclosed", encoding="utf-8")
    status, _payload = client.post("/api/history/config", {"directory": str(run_dir)})
    assert status == 400


def test_http_body_error_branches(client: ApiClient) -> None:
    split = urlsplit(client.base_url)
    host, port = split.hostname or "127.0.0.1", split.port or 80

    def raw(
        method: str, path: str, headers: dict[str, str], body: bytes | None = None
    ) -> tuple[int, bytes]:
        connection = http.client.HTTPConnection(host, port, timeout=10)
        connection.putrequest(method, path, skip_accept_encoding=True)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders(body)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    auth = {"X-GigaXML-Token": TOKEN}

    status, data = raw("POST", "/api/open", auth)
    assert status == 400
    assert b"document path" in data

    status, data = raw("POST", "/api/open", {**auth, "Content-Length": "abc"})
    assert status == 400
    assert b"invalid Content-Length" in data

    status, data = raw("POST", "/api/open", {**auth, "Content-Length": "-1"})
    assert status == 400
    assert b"invalid Content-Length" in data

    status, data = raw("POST", "/api/open", {**auth, "Content-Length": str(MAX_BODY_BYTES + 1)})
    assert status == 413
    assert b"too large" in data

    status, data = raw("POST", "/api/open", {**auth, "Content-Length": "0"})
    assert status == 400
    assert b"document path" in data

    status, data = raw(
        "POST",
        "/api/open",
        {**auth, "Content-Length": "2", "Content-Type": "application/json"},
        b"[]",
    )
    assert status == 400
    assert b"JSON object" in data

    status, _data = raw("POST", "/not-api", {**auth, "Content-Length": "0"})
    assert status == 404


def test_static_file_error_branches(
    client: ApiClient, workbench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status, _, _ = client.raw_get("/%2f")
    assert status == 404

    original_static = workbench.static_dir
    empty = tmp_path / "empty-static"
    empty.mkdir()
    workbench.static_dir = empty
    status, body, _ = client.raw_get("/")
    assert status == 503
    assert b"not built" in body
    workbench.static_dir = original_static

    original_resolve = pathlib.Path.resolve

    def failing_resolve(self: pathlib.Path, *args: object, **kwargs: object) -> pathlib.Path:
        if str(self).startswith(str(original_static)):
            raise OSError("cannot resolve")
        return original_resolve(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "resolve", failing_resolve)
    status, _, _ = client.raw_get("/assets/app.js")
    assert status == 404


def test_dispatch_internal_error_is_500(
    client: ApiClient, workbench: Workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(
        _method: str, _path: str, _body: dict[str, object]
    ) -> tuple[int, dict[str, object]]:
        raise RuntimeError("boom")

    monkeypatch.setattr(workbench, "handle_api", explode)
    status, payload = client.get("/api/state")
    assert status == 500
    assert "internal error" in payload["error"]


def test_stream_error_branches(
    client: ApiClient, workbench: Workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    status, _, _ = client.raw_get("/api/jobs/a/b/stream")
    assert status == 404
    status, _, _ = client.raw_get("/api/jobs/does-not-exist/stream")
    assert status == 404

    job = workbench.jobs.start("inspect", ["inspect", "--help"])
    client.wait_job(job.id)
    status, body, _ = client.raw_get(f"/api/jobs/{job.id}/stream?token={TOKEN}&after=abc")
    assert status == 200
    assert b"event:" in body

    # A job with no events and no end yet gets a keepalive comment.
    idle = Job("keepalive", "test", [])
    workbench.jobs._jobs[idle.id] = idle
    workbench.jobs._order.append(idle.id)
    monkeypatch.setattr(server_module, "STREAM_WAIT_SECONDS", 0.01)
    split = urlsplit(client.base_url)
    connection = http.client.HTTPConnection(
        split.hostname or "127.0.0.1", split.port or 80, timeout=10
    )
    connection.request("GET", f"/api/jobs/{idle.id}/stream?token={TOKEN}")
    response = connection.getresponse()
    assert response.status == 200
    line = response.fp.readline()
    assert line.strip() == b": keepalive"
    idle._done = True
    connection.close()


def test_main_entry_point_parses_arguments_and_stops(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class _FakeJobs:
        def __init__(self) -> None:
            self.shutdown_called = False

        def shutdown(self) -> None:
            self.shutdown_called = True

    class _FakeWorkspace:
        state_dir = tmp_path

    class _FakeWorkbench:
        token = "test-token"
        workspace = _FakeWorkspace()
        jobs = _FakeJobs()

    class _FakeServer:
        server_address = ("127.0.0.1", 12345)

        def __init__(self) -> None:
            self.closed = False

        def serve_forever(self, poll_interval: float = 0.5) -> None:
            del poll_interval
            raise KeyboardInterrupt

        def server_close(self) -> None:
            self.closed = True

    fake_server = _FakeServer()
    fake_workbench = _FakeWorkbench()
    opened: list[str] = []

    def fake_create_server(*_args: object, **_kwargs: object) -> tuple[object, object]:
        return fake_server, fake_workbench

    monkeypatch.setattr(server_module, "create_server", fake_create_server)
    monkeypatch.setattr(server_module.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setenv("GIGAXML_WEB_PORT", "8765")
    monkeypatch.setenv("GIGAXML_WEB_TOKEN", "env-token")
    monkeypatch.setenv("GIGAXML_GUI_STATE_DIR", str(tmp_path))

    assert server_module.main(["--open"]) == 0
    assert opened and "test-token" in opened[0]
    assert fake_workbench.jobs.shutdown_called
    assert fake_server.closed
