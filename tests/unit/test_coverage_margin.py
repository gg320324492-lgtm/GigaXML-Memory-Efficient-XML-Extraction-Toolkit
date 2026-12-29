"""Extra unit coverage for parser-free helpers around reports and platform metrics."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gigaxml import run_metrics
from gigaxml.errors import InspectionError
from gigaxml.web import workspace as workspace_module
from gigaxml.web.workspace import ApiError, Workspace
from gigaxml.workbench.job_history import (
    HistoryEntry,
    JobHistory,
    interrupted_run,
    read_report,
    scan,
)


def test_run_metrics_peak_readers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_metrics, "_peak_reader", lambda: None)
    assert run_metrics.peak_rss_mb() is None
    assert run_metrics.peak_rss_source() is None

    monkeypatch.setattr(run_metrics, "_peak_reader", lambda: ("counter", lambda: 12.5))
    assert run_metrics.peak_rss_mb() == 12.5
    assert run_metrics.peak_rss_source() == "counter"

    assert run_metrics._vmhwm_mib("VmHWM:\t 2048 kB\n") == 2.0
    assert run_metrics._vmhwm_mib("Other: 1 kB\n") is None

    fake_path = SimpleNamespace(read_text=lambda **_kwargs: "VmHWM: 4096 kB\n")
    monkeypatch.setattr(run_metrics, "Path", lambda _value: fake_path)
    assert run_metrics._linux_vmhwm_mb() == 4.0

    def raise_os_error(**_kwargs: object) -> str:
        raise OSError("missing")

    monkeypatch.setattr(
        run_metrics, "Path", lambda _value: SimpleNamespace(read_text=raise_os_error)
    )
    assert run_metrics._linux_vmhwm_mb() is None


def test_run_metrics_platform_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_metrics.sys, "platform", "win32")
    name, reader = run_metrics._peak_reader()  # type: ignore[misc]
    assert "PeakWorkingSetSize" in name
    assert callable(reader)

    monkeypatch.setattr(run_metrics.sys, "platform", "linux")
    name, reader = run_metrics._peak_reader()  # type: ignore[misc]
    assert "VmHWM" in name
    assert callable(reader)

    fake_resource = SimpleNamespace(
        RUSAGE_SELF=0,
        getrusage=lambda _who: SimpleNamespace(ru_maxrss=2048 * 1024),
    )
    monkeypatch.setitem(sys.modules, "resource", fake_resource)

    monkeypatch.setattr(run_metrics.sys, "platform", "darwin")
    name, reader = run_metrics._peak_reader()  # type: ignore[misc]
    assert "bytes" in name
    assert reader() == 2.0

    monkeypatch.setattr(run_metrics.sys, "platform", "freebsd")
    name, reader = run_metrics._peak_reader()  # type: ignore[misc]
    assert "KiB" in name
    assert reader() == 2048.0


def test_job_history_unreadable_reports_and_store(tmp_path: Path) -> None:
    missing = read_report(tmp_path / "missing.json")
    assert missing.readable is False
    assert "could not be read" in str(missing.unreadable_reason)

    invalid = tmp_path / "invalid.json"
    invalid.write_text("{not json", encoding="utf-8")
    entry = read_report(invalid)
    assert entry.readable is False
    assert "not valid JSON" in str(entry.unreadable_reason)

    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    entry = read_report(array)
    assert entry.readable is False
    assert "not a JSON object" in str(entry.unreadable_reason)

    dated = tmp_path / "dated.json"
    dated.write_text('{"started_at": "not-a-date", "finished_at": "bad"}', encoding="utf-8")
    entry = read_report(dated)
    assert entry.readable is True
    assert entry.started_at is None
    assert entry.finished_at is None

    store = tmp_path / "history.json"
    history = JobHistory(store)
    assert history.store == store
    store.write_text("[]", encoding="utf-8")
    assert history.directories() == ()
    store.write_text('{"directories": "bad"}', encoding="utf-8")
    assert history.directories() == ()
    history.clear()
    assert history.directories() == ()


def test_job_history_interrupted_and_duplicate_scan(tmp_path: Path) -> None:
    directory = tmp_path / "interrupted"
    directory.mkdir()
    (directory / "checkpoint.json").write_text("{broken", encoding="utf-8")
    entry = interrupted_run(directory)
    assert entry.readable is False
    assert "checkpoint could not be read" in str(entry.unreadable_reason)

    report_dir = tmp_path / "report-dir"
    report_dir.mkdir()
    (report_dir / "run-report.json").write_text("{}", encoding="utf-8")
    entries = scan([report_dir, report_dir])
    assert len(entries) == 1


def test_workspace_error_and_history_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_render(_candidate: object, **kwargs: object) -> str:
        assert "candidate_index" in kwargs
        raise InspectionError("cannot render")

    monkeypatch.setattr(workspace_module.candidate_config, "render_config", fail_render)
    with pytest.raises(workspace_module.ConfigValidationError, match="cannot render"):
        workspace_module.render_candidate_config({})

    report = tmp_path / "run-report.json"
    report.write_text("{broken", encoding="utf-8")
    entry = HistoryEntry(
        report_path=report,
        directory=tmp_path,
        rows=7,
        checkpoint_directory=tmp_path,
    )
    assert Workspace._rows_total(entry) == 7

    workspace = Workspace(tmp_path / "state")

    class BrokenDirectory:
        def resolve(self) -> Path:
            raise OSError("cannot resolve")

    monkeypatch.setattr(workspace.history, "directories", lambda: (BrokenDirectory(),))
    with pytest.raises(ApiError) as error:
        workspace._remembered_directory(str(tmp_path / "not-remembered"))
    assert error.value.status == 404
