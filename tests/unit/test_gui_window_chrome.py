"""The frameless window chrome: hit-testing, buttons, sidebar and drag helpers."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import textwrap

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
    WS_POPUP,
    WS_THICKFRAME,
    TopBar,
    enable_native_resize,
    resizable_frame_style,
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


def test_resizable_frame_style_adds_thickframe_and_drops_popup() -> None:
    """A frameless WS_POPUP window needs WS_THICKFRAME for native edge resizing."""
    original = WS_POPUP | 0x10000000 | 0x00080000
    styled = resizable_frame_style(original)
    assert styled & WS_THICKFRAME
    assert not styled & WS_POPUP
    assert styled & 0x10000000
    assert styled & 0x00080000


def test_enable_native_resize_is_a_noop_off_windows(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    del app
    monkeypatch.setattr("gigaxml.gui.widgets.window_chrome.sys.platform", "linux")
    assert enable_native_resize(QWidget()) is False


_WINDOWS_FRAME_PROBE = textwrap.dedent(
    """
    import ctypes
    import sys
    import time
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from gigaxml.gui.main_window import MainWindow
    from gigaxml.gui.widgets.window_chrome import WS_POPUP, WS_THICKFRAME

    app = QApplication([])
    window = MainWindow(state_dir=Path(sys.argv[1]) / "state")
    window.show()
    for _ in range(20):
        app.processEvents()
        time.sleep(0.02)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    style = int(user32.GetWindowLongPtrW(int(window.winId()), -16))
    assert style & WS_THICKFRAME, hex(style)
    assert not style & WS_POPUP, hex(style)
    print(f"style={style:#x}")
    window.close()
    """
)


def test_the_shown_window_has_a_native_resizable_frame(tmp_path: pathlib.Path) -> None:
    """On the real Windows platform plugin the window carries WS_THICKFRAME.

    CI runs the suite under the offscreen plugin, where ``winId()`` is not an HWND. On
    Windows this test launches a child with the real ``windows`` plugin so the platform
    leg checks the native style instead of skipping; elsewhere it still skips.
    """
    if sys.platform != "win32":
        pytest.skip("needs the real Windows platform plugin")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "windows"
    completed = subprocess.run(
        [sys.executable, "-c", _WINDOWS_FRAME_PROBE, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "style=0x" in completed.stdout
