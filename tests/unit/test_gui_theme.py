"""The desktop style sheet carries the C1 palette and stays renderable in both modes."""

from __future__ import annotations

import re

from gigaxml.gui.theme import DARK, LIGHT, stylesheet, tokens


def test_light_tokens_match_the_web_workbench_c1_palette() -> None:
    assert LIGHT["bg"] == "#f6f9f9"
    assert LIGHT["card"] == "#ffffff"
    assert LIGHT["line"] == "#e3ecec"
    assert LIGHT["acc"] == "#0d9488"
    assert LIGHT["acc2"] == "#14b8a6"
    assert LIGHT["blue"] == "#3b82f6"


def test_dark_tokens_are_a_separate_palette_with_the_same_keys() -> None:
    assert set(DARK) == set(LIGHT)
    assert DARK["bg"] != LIGHT["bg"]
    assert DARK["ink"] != LIGHT["ink"]
    assert DARK["acc"] != LIGHT["acc"]
    assert tokens(True) is DARK
    assert tokens(False) is LIGHT


def test_stylesheet_targets_the_core_widgets_in_both_modes() -> None:
    for dark, palette in ((False, LIGHT), (True, DARK)):
        qss = stylesheet(dark)
        assert palette["bg"] in qss
        assert palette["acc"] in qss
        for selector in (
            "QMainWindow",
            "QTabWidget::pane",
            "QTabBar::tab:hover:!selected",
            "QTabBar::tab:selected",
            "QTabBar::tab:pressed",
            "QPushButton:hover",
            "QPushButton:pressed",
            "QPushButton:disabled",
            "QPushButton:focus",
            "QPushButton:default",
            "QPushButton:default:focus",
            "QToolButton:hover",
            "QTableView",
            "QTableView::item:hover",
            "QTableView::item:selected",
            "QHeaderView::section",
            "QProgressBar::chunk",
            "QLineEdit:focus",
            "QComboBox:focus",
            "QCheckBox::indicator:hover",
            'QLabel#field_message[state="error"]',
            'QLabel#result_headline[state="warning"]',
            'QLabel#history_headline[state="warning"]',
            "QWidget#empty_state",
            "QLabel#empty_state_icon",
            "QLabel#empty_state_title",
            "QLabel#empty_state_description",
            "QPushButton#empty_state_action",
        ):
            assert selector in qss, selector


def test_unresolved_placeholders_are_not_left_in_the_output() -> None:
    for dark in (False, True):
        assert not re.search(r"\{[a-z0-9_]+\}", stylesheet(dark))


def test_dark_and_light_stylesheets_differ() -> None:
    assert stylesheet(False) != stylesheet(True)


def test_the_selected_tab_border_is_complete_on_every_side() -> None:
    """A transparent bottom border made the selected pill look cut off at the bottom."""
    for dark in (False, True):
        qss = stylesheet(dark)
        tab_rule = qss[qss.index("QTabBar::tab {") : qss.index("QTabBar::tab:hover:!selected")]
        selected_rule = qss[
            qss.index("QTabBar::tab:selected {") : qss.index("QTabBar::tab:selected:hover")
        ]
        assert "border-bottom" not in tab_rule
        assert "border-bottom" not in selected_rule
        assert f"border-color: {tokens(dark)['acc_border']};" in selected_rule


def test_inner_tabs_are_compact_pills_not_the_old_top_navigation() -> None:
    """The preview tabs inherited 22px top padding from the retired top navigation.

    That padding was for the old grouped tab bar, which is no longer on screen. The
    preview panel's tabs are the only visible QTabBar left, so they must be compact
    pills sized to their label, with a lighter pane inside the output card.
    """
    for dark in (False, True):
        qss = stylesheet(dark)
        tab_rule = qss[qss.index("QTabBar::tab {") : qss.index("QTabBar::tab:hover:!selected")]
        assert "padding: 5px 12px;" in tab_rule
        assert "border-radius: 9px;" in tab_rule
        assert "22px" not in tab_rule
        preview_pane = qss[
            qss.index("QTabWidget#preview_tabs::pane {") : qss.index("QTabBar::tab {")
        ]
        assert "border-radius: 12px;" in preview_pane
        assert f"background: {tokens(dark)['card2']};" in preview_pane
