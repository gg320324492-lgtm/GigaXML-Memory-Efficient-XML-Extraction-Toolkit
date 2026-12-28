"""Reusable desktop widgets that know nothing about parsing or subprocesses."""

from gigaxml.gui.widgets.buttons import make_button, set_button_kind
from gigaxml.gui.widgets.empty_state import EmptyState
from gigaxml.gui.widgets.grouped_tab_bar import GroupedTabBar
from gigaxml.gui.widgets.page_header import PageHeader
from gigaxml.gui.widgets.section_card import SectionCard
from gigaxml.gui.widgets.sparkline import ProgressCurve
from gigaxml.gui.widgets.stat_card import StatCard
from gigaxml.gui.widgets.toast import Toast, ToastHost

__all__ = [
    "EmptyState",
    "GroupedTabBar",
    "PageHeader",
    "ProgressCurve",
    "SectionCard",
    "StatCard",
    "Toast",
    "ToastHost",
    "make_button",
    "set_button_kind",
]
