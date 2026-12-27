"""The desktop style sheet carries the C1 palette and stays renderable in both modes."""

from __future__ import annotations

import re

from gigaxml.gui.theme import DARK, LIGHT, stylesheet


def test_light_tokens_match_the_web_workbench_c1_palette() -> None:
    assert LIGHT["bg"] == "#f6f9f9"
    assert LIGHT["card"] == "#ffffff"
    assert LIGHT["line"] == "#e3ecec"
    assert LIGHT["acc"] == "#0d9488"
    assert LIGHT["acc2"] == "#14b8a6"
    assert LIGHT["blue"] == "#3b82f6"


def test_stylesheet_targets_the_core_widgets_in_both_modes() -> None:
    for dark, tokens in ((False, LIGHT), (True, DARK)):
        qss = stylesheet(dark)
        assert tokens["bg"] in qss
        assert tokens["acc"] in qss
        for selector in (
            "QMainWindow",
            "QTabWidget::pane",
            "QTabBar::tab:selected",
            "QPushButton:default",
            "QTableView",
            "QHeaderView::section",
            "QProgressBar::chunk",
            "QLineEdit:focus",
        ):
            assert selector in qss


def test_unresolved_placeholders_are_not_left_in_the_output() -> None:
    for dark in (False, True):
        assert not re.search(r"\{[a-z0-9_]+\}", stylesheet(dark))


def test_dark_and_light_stylesheets_differ() -> None:
    assert stylesheet(False) != stylesheet(True)
