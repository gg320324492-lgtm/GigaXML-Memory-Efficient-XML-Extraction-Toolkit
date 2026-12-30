"""UI-P2: page depth for documents, batch, execution, history and settings."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtCore import QEasingCurve, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from gigaxml.gui.i18n import tr
from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.progress import Progress
from gigaxml.gui.settings import Settings, SettingsStore
from gigaxml.gui.theme import LIGHT
from gigaxml.gui.widgets import SectionCard


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


@pytest.fixture
def window(app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path) -> MainWindow:
    assert QApplication.instance() is app
    store = SettingsStore(tmp_path / "state" / "settings.json")
    store.write(Settings(theme="light", language="en"))
    main = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(main)
    return main


def _config(tmp_path: pathlib.Path, name: str = "orders.yaml") -> pathlib.Path:
    path = tmp_path / name
    path.write_text(
        "record: /catalog/products/product\nfields:\n  id:\n    path: '@id'\n",
        encoding="utf-8",
    )
    return path


def _report(directory: pathlib.Path, status: str, rows: int) -> pathlib.Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "out.csv").write_text("id\n1\n", encoding="utf-8")
    payload = {
        "status": status,
        "source": str(directory / "doc.xml"),
        "rows": rows,
        "rejected": 0,
        "elapsed_seconds": 1.2,
        "peak_rss_mb": 14.5,
        "output": str(directory / "out.csv"),
        "format": "csv",
    }
    if status == "failed":
        payload["error"] = {"type": "FieldTypeError", "message": "bad value"}
    report = directory / "run-report.json"
    report.write_text(json.dumps(payload), encoding="utf-8")
    return report


# --- document page ------------------------------------------------------------


def test_document_recent_configs_empty_populated_and_missing(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    panel = window.document_panel()
    assert not panel._config_empty.isHidden()
    assert panel.config_list_text() == ""

    config = _config(tmp_path)
    window.config_library().note_opened(config)
    panel.refresh_configs()
    assert "orders.yaml" in panel.config_list_text()
    assert panel._config_empty.isHidden()
    assert not panel._config_list.isHidden()

    window.config_library().save("saved", "record: /catalog/products/product\nfields: {}\n")
    panel.refresh_configs()
    assert "saved" in panel.config_list_text()

    config.unlink()
    panel.refresh_configs()
    assert "(missing)" in panel.config_list_text()
    assert "not there" in panel.config_note_text()


def test_activating_recent_config_loads_it_and_switches_to_execute(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    config = _config(tmp_path)
    window.config_library().note_opened(config)
    panel = window.document_panel()
    panel.refresh_configs()
    item = panel._config_list.item(0)
    assert item is not None
    panel._open_config_item(item)
    assert window.execution_panel()._config.text() == str(config)
    assert window.tabs().currentWidget() is window._execute_tab
    assert "config loaded" in window._toast_host.last_message()
    window._toast_host.clear()


def test_saving_a_config_refreshes_the_document_page(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(window.document_panel(), "refresh_configs", lambda: calls.append(True))
    window.field_panel().config_saved.emit()
    assert calls == [True]


# --- batch page ---------------------------------------------------------------


def test_batch_cards_progress_and_status_pills(window: MainWindow, tmp_path: pathlib.Path) -> None:
    panel = window._batch
    assert not panel._empty.isHidden()
    assert panel._table.isHidden()
    assert panel._stat_waiting.value_text() == "0"

    docs = []
    for name in ("a.xml", "b.xml", "c.xml"):
        path = tmp_path / name
        path.write_text("<root/>", encoding="utf-8")
        docs.append(path)
    panel.add_documents(docs)

    assert panel._empty.isHidden()
    assert not panel._table.isHidden()
    assert panel._stat_waiting.value_text() == "3"
    assert panel._stat_done.value_text() == "0"
    assert panel._progress.maximum() == 3
    assert panel._progress.value() == 0
    assert panel._table.rowCount() == 3
    assert panel._table.columnWidth(1) == 120
    assert panel._table.rowHeight(0) == 36

    pill = panel._table.cellWidget(0, 1)
    assert isinstance(pill, QLabel)
    assert pill.text() == tr("waiting")
    assert pill.property("state") == "idle"
    item = panel._table.item(0, 1)
    assert item is not None and item.text() == tr("waiting")
    assert item.foreground().color().alpha() == 0

    jobs = panel.queue().jobs
    panel.queue().note_finished(jobs[0], ok=True)
    panel.queue().note_finished(jobs[1], ok=False, detail="bad")
    panel.queue().skip(jobs[2], "cancelled")
    panel.refresh()

    assert panel._stat_done.value_text() == "1"
    assert panel._stat_failed.value_text() == "1"
    assert panel._stat_skipped.value_text() == "1"
    assert panel._stat_waiting.value_text() == "0"
    assert panel._progress.value() == 3
    assert panel._table.cellWidget(0, 1).property("state") == "success"
    assert panel._table.cellWidget(1, 1).property("state") == "error"
    assert panel._table.cellWidget(2, 1).property("state") == "warning"


def test_batch_refreshes_reuse_status_pills_without_stacking(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    """Every refresh used to create another QLabel and leave the old one as an orphan."""
    panel = window._batch
    docs = []
    for name in ("a.xml", "b.xml"):
        path = tmp_path / name
        path.write_text("<root/>", encoding="utf-8")
        docs.append(path)
    panel.add_documents(docs)
    for _ in range(3):
        panel.refresh()

    def live_pills() -> list[QLabel]:
        return panel._table.findChildren(QLabel, "status_pill")

    assert len(live_pills()) == 2
    assert {id(pill) for pill in live_pills()} == {
        id(panel._table.cellWidget(row, 1)) for row in range(2)
    }

    panel.queue().note_finished(panel.queue().jobs[0], ok=True)
    panel.refresh()
    panel.refresh()
    assert len(live_pills()) == 2
    assert panel._table.cellWidget(0, 1).text() == tr("done")
    assert panel._table.cellWidget(1, 1).text() == tr("waiting")

    panel._table.setCurrentCell(0, 0)
    assert panel.remove_selected() is True
    panel.refresh()
    assert panel._table.rowCount() == 1
    assert len(live_pills()) == 1
    assert panel._table.cellWidget(0, 1).text() == tr("waiting")


def test_batch_drop_accepts_multiple_documents(window: MainWindow, tmp_path: pathlib.Path) -> None:
    panel = window._batch
    docs = []
    for name in ("one.xml", "two.xml"):
        path = tmp_path / name
        path.write_text("<root/>", encoding="utf-8")
        docs.append(path)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in docs])
    enter = QDragEnterEvent(
        QPoint(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    panel.dragEnterEvent(enter)
    assert enter.isAccepted()
    drop = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    panel.dropEvent(drop)
    assert drop.isAccepted()
    assert len(panel.queue()) == 2


# --- execution page -----------------------------------------------------------


def test_execution_progress_cards_curve_log_and_animation(window: MainWindow, qtbot: QtBot) -> None:
    panel = window.execution_panel()
    panel._total = 100_000
    panel._show(Progress(records=42_000, rows=41_998, rejected=2, elapsed_seconds=3.2))

    assert panel._percent.text() == "42%"
    assert panel._status_pill.text() == tr("running")
    assert panel._status_pill.property("state") == "running"
    assert panel._stat_records.value_text() == "42,000"
    assert panel._stat_records.description_text() == tr("of {}").format("100,000")
    assert panel._stat_rows.value_text() == "41,998"
    assert panel._stat_rejected.value_text() == "2"
    assert panel._stat_elapsed.value_text() == "3.2s"
    assert panel._curve.point_count() == 1
    assert "42,000 records" in panel._log.toPlainText()
    animation = panel._bar_animation
    assert animation is not None
    assert animation.duration() == 300
    assert animation.easingCurve().type() == QEasingCurve.Type.OutCubic
    qtbot.waitUntil(lambda: panel._bar.value() == 42, timeout=1500)

    panel._show(Progress(records=60_000, rows=59_990, rejected=10, elapsed_seconds=4.5))
    assert panel._percent.text() == "60%"
    assert panel._curve.point_count() == 2
    assert len(panel._log.toPlainText().splitlines()) == 2

    panel._reset_progress()
    assert panel._percent.text() == "—"
    assert panel._status_pill.text() == tr("not started")
    assert panel._stat_records.value_text() == "0"
    assert panel._curve.point_count() == 0
    assert panel._log.toPlainText() == ""
    assert panel._bar.value() == 0


def test_execution_without_a_total_does_not_guess_a_percentage(window: MainWindow) -> None:
    panel = window.execution_panel()
    panel._total = None
    panel._show(Progress(records=123, rows=120, rejected=0, elapsed_seconds=0.5))
    assert panel._percent.text() == "—"
    assert panel._bar.maximum() == 0
    assert panel._curve.point_count() == 1
    panel._reset_progress()


# --- history page -------------------------------------------------------------


def test_history_cards_pills_and_context_menu(window: MainWindow, tmp_path: pathlib.Path) -> None:
    for index, (status, rows) in enumerate((("ok", 1200), ("failed", 0))):
        directory = tmp_path / f"run-{index}"
        _report(directory, status, rows)
        window.job_history().note(directory / "out.csv", checkpointing=False, config=None)

    panel = window.history_panel()
    panel.refresh()
    assert panel._stat_runs.value_text() == "2"
    assert panel._stat_ok.value_text() == "1"
    assert panel._stat_resumable.value_text() == "0"
    assert panel._stat_rows.value_text() == "1,200"
    assert panel._table.columnWidth(5) == 130
    assert panel._headline.text() == ""

    statuses = [panel.cell(row, 5) for row in range(2)]
    failed_row = statuses.index(tr("failed"))
    finished_row = statuses.index(tr("finished"))
    pill = panel._table.cellWidget(failed_row, 5)
    assert isinstance(pill, QLabel)
    assert pill.text() == tr("failed")
    assert pill.property("state") == "error"
    item = panel._table.item(failed_row, 5)
    assert item is not None and item.text() == tr("failed")
    assert item.foreground().color().alpha() == 0
    assert panel._table.item(failed_row, 0).foreground().color().name() == LIGHT["bad"]
    assert panel._table.cellWidget(finished_row, 5).property("state") == "success"

    emitted: list[str] = []
    panel.path_copy_requested.connect(emitted.append)
    menu = panel._context_menu(panel.entries()[failed_row])
    actions = {action.text(): action for action in menu.actions()}
    copy = actions[tr("Copy report path")]
    assert copy.isEnabled()
    copy.trigger()
    assert emitted == [str(panel.entries()[failed_row].report_path)]


def test_history_context_menu_forgets_a_directory(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    directory = tmp_path / "run"
    _report(directory, "ok", 5)
    window.job_history().note(directory / "out.csv", checkpointing=False, config=None)
    panel = window.history_panel()
    panel.refresh()
    assert len(panel.entries()) == 1
    panel._table.selectRow(0)
    menu = panel._context_menu(panel.entries()[0])
    actions = {action.text(): action for action in menu.actions()}
    actions[tr("Forget this directory")].trigger()
    assert panel.entries() == ()


# --- settings page ------------------------------------------------------------


def _visible_window_except(other: MainWindow) -> MainWindow:
    QApplication.processEvents()
    matches = [
        widget
        for widget in QApplication.topLevelWidgets()
        if isinstance(widget, MainWindow)
        and widget is not other
        and widget.isVisible()
        and widget._state_dir == other._state_dir
    ]
    assert len(matches) == 1, matches
    return matches[0]


def test_settings_cards_saved_note_and_menu_sync(window: MainWindow) -> None:
    panel = window._settings
    assert panel.findChild(SectionCard) is not None
    assert panel._saved_note.isHidden()

    panel.set_theme("dark")
    assert panel.current().theme == "dark"
    assert not panel._saved_note.isHidden()
    assert panel._saved_note.text() == tr("Saved")
    assert window._theme_actions["dark"].isChecked()

    panel.set_language("zh")
    switched = _visible_window_except(window)
    assert switched._settings.current().language == "zh"
    assert switched._language_actions["zh"].isChecked()
    assert switched.tabs().tabText(0) == "文档"

    switched._settings.set_theme("light")
    assert switched._theme_actions["light"].isChecked()
    switched.close()
