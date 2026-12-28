"""UI-P3: motion, menu polish, dark mode, high-DPI layout and screenshot regression."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPoint, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QScrollArea
from pytestqt.qtbot import QtBot

from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.progress import Progress
from gigaxml.gui.settings import Settings, SettingsStore
from gigaxml.gui.theme import DARK, LIGHT
from gigaxml.gui.widgets import ComboBox, SpinBox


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


def test_motion_durations_and_easing(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    qtbot.wait(50)
    window._fade_in(0)
    fade = window._fade_animation
    assert fade is not None
    assert fade.duration() == 180
    assert fade.easingCurve().type() == QEasingCurve.Type.OutCubic
    qtbot.waitUntil(lambda: window._fade_animation is None, timeout=1500)

    indicator = window._tab_bar._animation
    assert indicator.duration() == 200
    assert indicator.easingCurve().type() == QEasingCurve.Type.OutCubic
    window.tabs().setCurrentIndex(2)
    assert indicator.state() == QAbstractAnimation.State.Running
    qtbot.waitUntil(lambda: indicator.state() == QAbstractAnimation.State.Stopped, timeout=1500)
    assert window._tab_bar._indicator_width > 0

    toast = window._toast_host.show_toast("Saved", "success", duration_ms=10_000)
    assert window._toast_host._animations
    toast_animation = window._toast_host._animations[0]
    assert toast_animation.duration() == 200
    assert toast_animation.easingCurve().type() == QEasingCurve.Type.OutCubic
    qtbot.waitUntil(
        lambda: toast.graphicsEffect() is not None and toast.graphicsEffect().opacity() > 0.99,
        timeout=1500,
    )
    toast.close_button().click()
    qtbot.waitUntil(lambda: not window._toast_host.toasts(), timeout=1500)

    panel = window.execution_panel()
    panel._total = 100
    panel._show(Progress(records=40, rows=40, rejected=0, elapsed_seconds=0.2))
    bar_animation = panel._bar_animation
    assert bar_animation is not None
    assert bar_animation.duration() == 300
    assert bar_animation.easingCurve().type() == QEasingCurve.Type.OutCubic
    qtbot.waitUntil(lambda: panel._bar.value() == 40, timeout=1500)
    panel._reset_progress()


def test_menu_icons_and_shortcuts(window: MainWindow) -> None:
    menus = {action.text(): action.menu() for action in window.menuBar().actions()}
    file_menu = menus["&File"]
    actions = [action for action in file_menu.actions() if not action.isSeparator()]
    by_text = {action.text(): action for action in actions}
    assert by_text["&Open document…"].shortcut() == QKeySequence(QKeySequence.StandardKey.Open)
    assert by_text["&Save config…"].shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
    assert by_text["&Quit"].shortcut() == QKeySequence("Ctrl+Q")
    for action in actions:
        assert not action.icon().isNull(), action.text()

    theme_menu = by_text["Theme"].menu()
    language_menu = by_text["Language"].menu()
    assert theme_menu is not None and len(theme_menu.actions()) == 3
    assert language_menu is not None and len(language_menu.actions()) == 2
    for action in theme_menu.actions():
        assert not action.icon().isNull(), action.text()

    help_menu = menus["&Help"]
    for action in help_menu.actions():
        assert not action.icon().isNull(), action.text()

    view_menu = menus["&View"]
    assert len(view_menu.actions()) == 8
    for index, action in enumerate(view_menu.actions()):
        assert action.shortcut() == QKeySequence(f"Ctrl+{index + 1}")
        assert not action.icon().isNull()


def test_dark_mode_history_warning_uses_dark_token(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    directory = tmp_path / "run"
    directory.mkdir()
    (directory / "out.csv").write_text("id\n1\n", encoding="utf-8")
    report = {
        "status": "failed",
        "source": str(directory / "doc.xml"),
        "rows": 0,
        "elapsed_seconds": 1.0,
        "peak_rss_mb": 14.0,
        "output": str(directory / "out.csv"),
        "format": "csv",
        "error": {"type": "FieldTypeError", "message": "bad value"},
    }
    (directory / "run-report.json").write_text(json.dumps(report), encoding="utf-8")
    window.job_history().note(directory / "out.csv", checkpointing=False, config=None)
    panel = window.history_panel()
    panel.refresh()
    assert panel._table.item(0, 0).foreground().color().name() == LIGHT["bad"]

    window._settings.set_theme("dark")
    assert window._tab_bar._dark is True
    assert panel._table.item(0, 0).foreground().color().name() == DARK["bad"]
    window._settings.set_theme("light")
    assert panel._table.item(0, 0).foreground().color().name() == LIGHT["bad"]


def test_window_shrinks_and_every_page_scrolls(window: MainWindow, qtbot: QtBot) -> None:
    window.resize(900, 600)
    window.show()
    qtbot.wait(80)
    assert window.width() <= 900
    assert window.height() <= 600
    for index in range(window.tabs().count()):
        page = window.tabs().widget(index)
        assert page is not None
        assert page.findChild(QScrollArea) is not None, type(page).__name__
        assert page.minimumSizeHint().height() <= 300, type(page).__name__


def test_spin_box_and_combo_box_paint_and_step(app: QApplication, qtbot: QtBot) -> None:
    del app
    spin = SpinBox()
    qtbot.addWidget(spin)
    spin.setRange(0, 100)
    spin.setValue(10)
    spin.resize(160, 36)
    spin.show()
    qtbot.wait(30)
    assert not spin.grab().isNull()
    qtbot.mouseClick(spin, Qt.MouseButton.LeftButton, pos=QPoint(spin.width() - 10, 6))
    assert spin.value() == 11
    qtbot.mouseClick(spin, Qt.MouseButton.LeftButton, pos=QPoint(spin.width() - 10, 30))
    assert spin.value() == 10
    spin.set_dark(True)
    assert not spin.grab().isNull()

    combo = ComboBox()
    qtbot.addWidget(combo)
    combo.addItems(["Light", "Dark"])
    combo.resize(160, 36)
    combo.show()
    qtbot.wait(30)
    assert not combo.grab().isNull()
    combo.set_dark(True)
    assert not combo.grab().isNull()


_MATRIX_SCRIPT = """
import json
import pathlib
import tempfile
import time

from PySide6.QtWidgets import QApplication, QWidget

from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.settings import Settings, SettingsStore
from gigaxml.gui.widgets import PageHeader

app = QApplication([])
out = {}
with tempfile.TemporaryDirectory() as raw:
    root = pathlib.Path(raw)
    for theme in ("light", "dark"):
        for language in ("en", "zh"):
            state = root / f"{theme}-{language}"
            store = SettingsStore(state / "settings.json")
            store.write(Settings(theme=theme, language=language))
            window = MainWindow(state_dir=state)
            window.resize(1100, 720)
            window.show()
            for _ in range(20):
                app.processEvents()
                time.sleep(0.005)
            problems = []
            for index in range(window.tabs().count()):
                window.tabs().setCurrentIndex(index)
                window._finish_fade()
                for _ in range(5):
                    app.processEvents()
                    time.sleep(0.005)
                page = window.tabs().widget(index)
                if page.width() <= 0 or page.height() <= 0:
                    problems.append(f"page {index} has no size")
                for child in page.findChildren(QWidget):
                    if child.isVisible() and child.parentWidget() is page:
                        geometry = child.geometry()
                        if (
                            geometry.right() > page.width() + 1
                            or geometry.bottom() > page.height() + 1
                        ):
                            problems.append(f"page {index} child {type(child).__name__} overflows")
                header = page.findChild(PageHeader)
                if header is not None and header.width() < header.minimumSizeHint().width():
                    problems.append(f"page {index} header is clipped")
            image = window.grab().toImage()
            out[f"{theme}-{language}"] = {
                "width": image.width(),
                "height": image.height(),
                "dpr": image.devicePixelRatio(),
                "problems": problems,
            }
            window.close()
print(json.dumps(out))
"""


def test_high_dpi_screenshot_matrix() -> None:
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(repo_root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    for scale in (1.0, 1.5):
        env["QT_SCALE_FACTOR"] = str(scale)
        result = subprocess.run(
            [sys.executable, "-c", _MATRIX_SCRIPT],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        assert set(payload) == {
            "light-en",
            "light-zh",
            "dark-en",
            "dark-zh",
        }
        for name, entry in payload.items():
            assert entry["problems"] == [], f"{name} at {scale}: {entry['problems']}"
            assert entry["width"] == round(1100 * scale), f"{name} at {scale}"
            assert entry["height"] == round(720 * scale), f"{name} at {scale}"
            assert entry["dpr"] == pytest.approx(scale), f"{name} at {scale}"
