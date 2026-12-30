"""The frameless window chrome: hit-testing, buttons, sidebar and drag helpers."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from gigaxml.gui.i18n import set_language
from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.widgets.window_chrome import (
    HTBOTTOM,
    HTBOTTOMLEFT,
    HTBOTTOMRIGHT,
    HTLEFT,
    HTRIGHT,
    HTTOP,
    HTTOPLEFT,
    HTTOPRIGHT,
    TopBar,
    start_window_move,
    toggle_maximized,
    windows_hit_test,
)


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


def test_windows_hit_test_maps_every_border_and_corner() -> None:
    assert windows_hit_test(0, 100, 1000, 800) == HTLEFT
    assert windows_hit_test(999, 100, 1000, 800) == HTRIGHT
    assert windows_hit_test(500, 0, 1000, 800) == HTTOP
    assert windows_hit_test(500, 799, 1000, 800) == HTBOTTOM
    assert windows_hit_test(0, 0, 1000, 800) == HTTOPLEFT
    assert windows_hit_test(999, 0, 1000, 800) == HTTOPRIGHT
    assert windows_hit_test(0, 799, 1000, 800) == HTBOTTOMLEFT
    assert windows_hit_test(999, 799, 1000, 800) == HTBOTTOMRIGHT
    assert windows_hit_test(500, 400, 1000, 800) is None
    assert windows_hit_test(5, 5, 1000, 800, border=6) == HTTOPLEFT
    assert windows_hit_test(6, 6, 1000, 800, border=6) is None


def test_top_bar_buttons_emit_requests(app: QApplication, qtbot: QtBot) -> None:
    del app
    set_language("en")
    bar = TopBar()
    qtbot.addWidget(bar)
    calls: list[str] = []
    bar.minimize_requested.connect(lambda: calls.append("minimize"))
    bar.maximize_requested.connect(lambda: calls.append("maximize"))
    bar.close_requested.connect(lambda: calls.append("close"))

    bar.minimize_button().click()
    bar.maximize_button().click()
    bar.close_button().click()
    assert calls == ["minimize", "maximize", "close"]

    bar.set_maximized(True)
    assert bar.maximize_button().toolTip() == "Restore"
    bar.set_maximized(False)
    assert bar.maximize_button().toolTip() == "Maximize"


def test_start_window_move_is_safe_without_a_native_handle(app: QApplication) -> None:
    del app
    assert start_window_move(QWidget()) is False


def test_toggle_maximized_flips_window_state(
    app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    del app
    window = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(30)

    toggle_maximized(window)
    assert window.isMaximized() is True
    toggle_maximized(window)
    assert window.isMaximized() is False


def test_sidebar_groups_select_pages_and_switch_theme(
    app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    del app
    set_language("en")
    window = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(window)
    sidebar = window.sidebar()
    assert len(sidebar.buttons()) == 8
    assert sidebar.button(0).text() == "Document"
    assert sidebar.brand_mark().pixmap() is not None

    sidebar.button(5).click()
    assert window.tabs().currentIndex() == 5
    assert sidebar.current() == 5
    sidebar.set_current(1)
    assert sidebar.current() == 1

    sidebar.set_dark(True)
    assert sidebar.is_dark() is True
    sidebar.set_dark(False)
    assert sidebar.is_dark() is False
