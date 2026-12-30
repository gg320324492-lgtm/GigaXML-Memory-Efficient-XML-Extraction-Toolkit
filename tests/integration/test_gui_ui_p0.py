"""UI-P0: tab icons, Ctrl+1..8, brand mark, theme switching and EmptyState."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from pytestqt.qtbot import QtBot

from gigaxml.gui.field_rows import FieldRow
from gigaxml.gui.job_history import JobHistory
from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.panels.batch import BatchPanel
from gigaxml.gui.panels.history import HistoryPanel
from gigaxml.gui.panels.results import ResultPanel
from gigaxml.gui.run_report import RunOutcome
from gigaxml.gui.theme import DARK, LIGHT
from gigaxml.gui.widgets import EmptyState


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


@pytest.fixture
def window(app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path) -> MainWindow:
    assert QApplication.instance() is app
    main = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(main)
    return main


def _digest(icon: QIcon, size: int = 18) -> bytes:
    return icon.pixmap(size).toImage().bits().tobytes()


def test_every_tab_has_an_icon_and_a_ctrl_number_shortcut(window: MainWindow) -> None:
    tabs = window.tabs()
    assert tabs.count() == 8
    assert len(window._tab_actions) == 8
    for index in range(8):
        assert not tabs.tabIcon(index).isNull(), f"tab {index} has no icon"
        action = window._tab_actions[index]
        assert action.shortcut().toString() == f"Ctrl+{index + 1}"
        action.trigger()
        assert tabs.currentIndex() == index


def test_ctrl_number_switches_tabs(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    window.activateWindow()
    qtbot.wait(50)
    qtbot.keyClick(window, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    assert window.tabs().currentIndex() == 2


def test_the_view_menu_lists_the_page_shortcuts(window: MainWindow) -> None:
    menus = [action.text() for action in window.menuBar().actions()]
    assert "&View" in menus
    view = next(action.menu() for action in window.menuBar().actions() if action.text() == "&View")
    assert [action.shortcut().toString() for action in view.actions()] == [
        f"Ctrl+{index + 1}" for index in range(8)
    ]


def test_a_single_brand_mark_lives_in_the_sidebar(window: MainWindow) -> None:
    assert window.windowTitle() == "GigaXML"
    assert not window.windowIcon().isNull()
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert window.tabs().tabBar().isHidden()
    assert window.tabs().cornerWidget(Qt.Corner.TopLeftCorner) is None
    marks = [label for label in window.findChildren(QLabel) if label.objectName() == "brand_mark"]
    assert len(marks) == 1
    mark = window.sidebar().brand_mark()
    assert mark is marks[0]
    assert isinstance(mark, QLabel) and mark.pixmap() is not None
    texts = [label.text() for label in window.findChildren(QLabel)]
    assert not any("Desktop Workbench" in text for text in texts)
    assert not any("GigaXML ·" in text for text in texts)


def test_theme_switches_stylesheet_tab_icons_and_empty_state(
    window: MainWindow, app: QApplication
) -> None:
    tabs = window.tabs()
    try:
        window._apply_theme("light")
        light_qss = app.styleSheet()
        light_icon = _digest(tabs.tabIcon(0))
        assert LIGHT["bg"] in light_qss
        assert window._batch.empty_state()._dark is False

        window._apply_theme("dark")
        dark_qss = app.styleSheet()
        dark_icon = _digest(tabs.tabIcon(0))
        assert DARK["bg"] in dark_qss
        assert dark_qss != light_qss
        assert dark_icon != light_icon
        assert window._batch.empty_state()._dark is True
    finally:
        window._apply_theme("system")


def test_empty_state_widget_contract(app: QApplication, qtbot: QtBot) -> None:
    del app
    empty = EmptyState(
        icon="inbox",
        title="Nothing here",
        description="Add something to begin.",
        action_text="Add",
        hint="You can also drop a file.",
    )
    qtbot.addWidget(empty)
    assert empty.title_text() == "Nothing here"
    assert empty.description_text() == "Add something to begin."
    assert empty.action_text() == "Add"
    assert empty.hint_text() == "You can also drop a file."
    assert empty.icon_label().pixmap() is not None
    assert not empty.action_button().isHidden()
    assert not empty._hint.isHidden()

    fired: list[bool] = []
    empty.action_clicked.connect(lambda: fired.append(True))
    qtbot.mouseClick(empty.action_button(), Qt.MouseButton.LeftButton)
    assert fired == [True]

    before = empty.icon_label().pixmap().toImage().bits().tobytes()
    empty.set_dark(True)
    after = empty.icon_label().pixmap().toImage().bits().tobytes()
    assert before != after
    empty.set_icon("check")
    assert empty.icon_label().pixmap().toImage().bits().tobytes() != after
    empty.set_action_text("")
    assert empty.action_button().isHidden()
    empty.set_hint("")
    assert empty._hint.isHidden()


def test_batch_empty_state_replaces_the_blank_table(
    app: QApplication, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del app
    panel = BatchPanel()
    assert panel.is_empty_state_shown()
    assert panel.empty_state().title_text() == "No documents queued."
    assert panel.empty_state().action_text() == "Add documents…"
    assert panel._table.isHidden()
    assert panel._summary.isHidden()

    calls: list[bool] = []
    monkeypatch.setattr(panel, "_choose_documents", lambda: calls.append(True))
    panel.empty_state().action_button().click()
    assert calls == [True]

    panel.add_documents([tmp_path / "one.xml"])
    assert not panel.is_empty_state_shown()
    assert not panel._table.isHidden()
    assert not panel._summary.isHidden()
    assert "1 to go" in panel._summary.text()


def test_history_empty_state_and_refresh(app: QApplication, tmp_path: pathlib.Path) -> None:
    del app
    history = JobHistory(tmp_path / "history.json")
    panel = HistoryPanel(history)
    assert panel.is_empty_state_shown()
    assert panel.empty_state().title_text() == "no runs recorded yet"
    assert panel.empty_state().action_text() == "Refresh"
    assert panel._table.isHidden()
    assert panel._headline.isHidden()

    fired: list[bool] = []
    panel.empty_state().action_clicked.connect(lambda: fired.append(True))
    panel.empty_state().action_button().click()
    assert fired == [True]

    (tmp_path / "run-report.json").write_text(
        json.dumps({"rows": 2, "rejected": 0, "output": str(tmp_path / "out.csv")}),
        encoding="utf-8",
    )
    history.note(tmp_path / "out.csv", checkpointing=False)
    panel.refresh()
    assert not panel.is_empty_state_shown()
    assert not panel._table.isHidden()
    assert panel.row_count() == 1


def test_result_panel_no_summary_uses_empty_state(app: QApplication) -> None:
    del app
    panel = ResultPanel()
    panel.show_summary(None)
    assert not panel.empty_state().isHidden()
    assert panel.empty_state().title_text() == "finished"
    assert panel.empty_state().description_text() == "the tool wrote no summary for this run"
    assert panel.headline_text() == "finished"
    assert panel.detail_text() == "the tool wrote no summary for this run"
    assert panel.is_warning() is False

    outcome = RunOutcome(
        rows=3,
        rejected=0,
        rejected_path=None,
        elapsed_seconds=0.5,
        output=None,
        format="csv",
    )
    panel.show_summary(outcome)
    assert panel.empty_state().isHidden()
    assert not panel._headline.isHidden()
    assert "3 rows" in panel.headline_text()

    panel.show_unfinished(None)
    assert panel.empty_state().isHidden()
    assert panel.is_warning() is True
    panel.clear()
    assert panel.isHidden()
    assert panel.empty_state().isHidden()


def test_field_panel_uses_error_state_property(window: MainWindow) -> None:
    panel = window.field_panel()
    panel.set_record_path("/catalog/products/product")
    panel.set_rows([])
    assert panel._message.property("state") == "error"
    panel.set_rows([FieldRow("id", "@id")])
    assert panel._message.property("state") == ""
    assert isinstance(panel._message, QLabel)
    assert isinstance(panel._export, QPushButton)
