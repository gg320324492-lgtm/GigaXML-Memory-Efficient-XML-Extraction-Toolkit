"""UI-P1 widgets: headers, cards, toasts, progress curve and grouped tabs."""

from __future__ import annotations

import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QTabWidget, QWidget
from pytestqt.qtbot import QtBot

from gigaxml.gui.theme import DARK, LIGHT
from gigaxml.gui.widgets import (
    GroupedTabBar,
    PageHeader,
    ProgressCurve,
    SectionCard,
    StatCard,
    ToastHost,
    make_button,
    set_button_kind,
)
from gigaxml.gui.widgets.grouped_tab_bar import TAB_GROUPS


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


def test_page_header_renders_accent_and_actions(app: QApplication, qtbot: QtBot) -> None:
    del app
    header = PageHeader(
        eyebrow="STEP 01",
        title="Start with a large document.",
        description="desc",
        accent="large document",
    )
    qtbot.addWidget(header)
    assert header.eyebrow_text() == "STEP 01"
    assert header.title_text() == "Start with a large document."
    assert header.description_text() == "desc"
    assert header._title_label.textFormat() == Qt.TextFormat.RichText
    assert LIGHT["acc"] in header._title_label.text()
    header.set_dark(True)
    assert DARK["acc"] in header._title_label.text()

    calls: list[bool] = []
    button = header.add_button("Go", lambda: calls.append(True), kind="primary")
    assert button.property("kind") == "primary"
    button.click()
    assert calls == [True]

    header.set_title("Plain title")
    assert header._title_label.textFormat() == Qt.TextFormat.PlainText
    assert header._title_label.text() == "Plain title"


def test_section_card_slots_and_visibility(app: QApplication, qtbot: QtBot) -> None:
    del app
    card = SectionCard(title="Queue", badge="3")
    qtbot.addWidget(card)
    assert card.title_text() == "Queue"
    assert card.badge_text() == "3"

    label = QLabel("body", card)
    card.add_widget(label)
    assert label.parentWidget() is card
    footer = QLabel("footer", card)
    card.add_footer_widget(footer)
    assert not card._footer_widget.isHidden()

    card.set_badge("")
    assert card._badge.isHidden()
    card.set_header_visible(False)
    assert card._header_widget.isHidden()


def test_stat_card_updates(app: QApplication, qtbot: QtBot) -> None:
    del app
    card = StatCard(label="ROWS", value="0", description="written")
    qtbot.addWidget(card)
    assert card.label_text() == "ROWS"
    assert card.value_text() == "0"
    assert card.description_text() == "written"
    card.set_value("1,200")
    card.set_description("")
    assert card.value_text() == "1,200"
    assert card._description.isHidden()


def test_toast_host_shows_and_dismisses(app: QApplication, qtbot: QtBot) -> None:
    del app
    parent = QWidget()
    parent.resize(640, 480)
    qtbot.addWidget(parent)
    host = ToastHost(parent)
    toast = host.show_toast("Saved", "success", duration_ms=30)
    assert host.toasts() == (toast,)
    assert host.last_message() == "Saved"
    assert toast.state_name() == "success"
    assert not host.isHidden()
    qtbot.waitUntil(lambda: not host.toasts(), timeout=1500)
    assert host.isHidden()


def test_toast_close_button_removes_it(app: QApplication, qtbot: QtBot) -> None:
    del app
    parent = QWidget()
    parent.resize(640, 480)
    qtbot.addWidget(parent)
    host = ToastHost(parent)
    toast = host.show_toast("One", "info", duration_ms=10_000)
    toast.close_button().click()
    assert host.toasts() == ()
    assert host.isHidden()


def test_progress_curve_paints_points(app: QApplication, qtbot: QtBot) -> None:
    del app
    curve = ProgressCurve()
    qtbot.addWidget(curve)
    curve.resize(240, 80)
    curve.add_value(1.0)
    curve.add_value(2.0)
    curve.add_value(1.5)
    assert curve.point_count() == 3
    assert not curve.grab().isNull()
    curve.set_dark(True)
    curve.clear()
    assert curve.point_count() == 0
    assert not curve.grab().isNull()


def test_grouped_tab_bar_covers_eight_tabs_and_paints(app: QApplication, qtbot: QtBot) -> None:
    del app
    tabs = QTabWidget()
    qtbot.addWidget(tabs)
    bar = GroupedTabBar(tabs)
    tabs.setTabBar(bar)
    for index in range(8):
        tabs.addTab(QWidget(), f"Tab {index}")
    assert isinstance(tabs.tabBar(), GroupedTabBar)
    covered = [index for _, indices in TAB_GROUPS for index in indices]
    assert covered == list(range(8))
    tabs.resize(720, 320)
    tabs.show()
    qtbot.wait(50)
    tabs.setCurrentIndex(2)
    qtbot.wait(250)
    assert bar._indicator_width > 0
    assert not bar.grab().isNull()
    bar.set_dark(True)
    assert not bar.grab().isNull()


def test_make_button_sets_kind_and_icon(app: QApplication, qtbot: QtBot) -> None:
    del app
    button = make_button("Start", kind="primary", icon_name="play")
    qtbot.addWidget(button)
    assert button.property("kind") == "primary"
    assert not button.icon().isNull()
    set_button_kind(button, "danger")
    assert button.property("kind") == "danger"
    set_button_kind(button, "unknown")
    assert button.property("kind") == "secondary"
