"""UI-P1: shared page headers, cards, grouped navigation, toasts and status bar."""

from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from gigaxml.gui.i18n import set_language
from gigaxml.gui.main_window import MainWindow, shortcuts_text
from gigaxml.gui.settings import Settings, SettingsStore
from gigaxml.gui.theme import DARK
from gigaxml.gui.widgets import PageHeader, SectionCard, Sidebar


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


def test_every_page_has_a_header_and_a_card(window: MainWindow) -> None:
    panels = (
        window.document_panel(),
        window.structure_panel(),
        window.field_panel(),
        window.preview_panel(),
        window.execution_panel(),
        window._batch,
        window.history_panel(),
        window._settings,
    )
    for panel in panels:
        assert panel.findChild(PageHeader) is not None, type(panel).__name__
        assert panel.findChild(SectionCard) is not None, type(panel).__name__


def test_sidebar_navigation_and_page_fade(window: MainWindow, qtbot: QtBot) -> None:
    tabs = window.tabs()
    sidebar = window.sidebar()
    assert isinstance(sidebar, Sidebar)
    assert tabs.tabBar().isHidden()
    assert len(sidebar.buttons()) == tabs.count() == 8
    assert sidebar.current() == 0
    sidebar.button(2).click()
    assert tabs.currentIndex() == 2
    assert sidebar.current() == 2
    assert window._fade_animation is not None
    qtbot.waitUntil(lambda: window._fade_animation is None, timeout=1000)
    page = tabs.widget(2)
    assert page is not None and page.graphicsEffect() is None
    tabs.setCurrentIndex(4)
    assert sidebar.current() == 4


def test_document_open_shows_toast_and_status(window: MainWindow, tmp_path: pathlib.Path) -> None:
    source = tmp_path / "doc.xml"
    source.write_text(
        "<catalog><products><product id='1'><name>A</name></product></products></catalog>",
        encoding="utf-8",
    )
    assert window.document_panel().open_document(source) is True
    assert "metadata read" in window._toast_host.last_message()
    assert "metadata read" in window.statusBar().currentMessage()
    window._toast_host.clear()


def test_theme_menu_actions_apply_theme(window: MainWindow, app: QApplication) -> None:
    assert set(window._theme_actions) == {"system", "light", "dark"}
    window._theme_actions["dark"].trigger()
    assert DARK["bg"] in app.styleSheet()
    assert window._theme_actions["dark"].isChecked()
    window._theme_actions["light"].trigger()
    assert window._theme_actions["light"].isChecked()
    window._theme_actions["system"].trigger()


def test_status_bar_stable_summary_and_version(window: MainWindow) -> None:
    assert window._status_summary.text() == "ready"
    assert window._status_version.text().startswith("v")
    assert window._status_dot.property("state") == "idle"


def test_document_header_save_config_button_reaches_fields(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(window.field_panel(), "choose_save_path", lambda: calls.append(True))
    window.document_panel()._save_config.click()
    assert calls == [True]


def test_page_headers_translate(app: QApplication, tmp_path: pathlib.Path) -> None:
    del app
    store = SettingsStore(tmp_path / "state" / "settings.json")
    store.write(Settings(language="zh"))
    main = MainWindow(state_dir=tmp_path / "state")
    try:
        assert main.document_panel()._header.title_text() == "从一份大文档开始。"
        assert main.execution_panel()._header.title_text() == "运行提取。"
    finally:
        main.close()
        set_language("en")


def test_shortcuts_text_lists_page_keys() -> None:
    text = shortcuts_text()
    assert "Ctrl+1" in text and "Ctrl+O" in text


def test_the_brand_mark_is_drawn_square_in_the_sidebar(window: MainWindow) -> None:
    """The mark used to be squeezed by a style-sheet margin on a scaled label."""
    mark = window.sidebar().brand_mark()
    assert mark.hasScaledContents() is False
    pixmap = mark.pixmap()
    assert not pixmap.isNull()
    logical = pixmap.size() / pixmap.devicePixelRatio()
    contents = mark.contentsRect()
    assert contents.width() >= logical.width()
    assert contents.height() >= logical.height()
    assert contents.width() == mark.width()


def test_empty_state_children_never_overlap(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    qtbot.wait(50)
    empty = window.document_panel()._recent_empty
    assert empty.minimumHeight() >= 196
    icon = empty.icon_label()
    title = empty._title
    description = empty._description
    action = empty.action_button()
    assert icon.geometry().bottom() < title.geometry().top()
    assert title.geometry().bottom() < description.geometry().top()
    assert description.geometry().bottom() < action.geometry().top()
