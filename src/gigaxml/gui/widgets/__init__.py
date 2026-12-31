"""Reusable desktop widgets that know nothing about parsing or subprocesses."""

from gigaxml.gui.widgets.buttons import make_button, set_button_kind
from gigaxml.gui.widgets.combo_box import ComboBox
from gigaxml.gui.widgets.empty_state import EmptyState
from gigaxml.gui.widgets.error_card import ErrorCard
from gigaxml.gui.widgets.grouped_tab_bar import GroupedTabBar
from gigaxml.gui.widgets.page_header import PageHeader
from gigaxml.gui.widgets.path_field import PathLineEdit, copy_path_button
from gigaxml.gui.widgets.scroll_area import scrollable_content
from gigaxml.gui.widgets.section_card import SectionCard
from gigaxml.gui.widgets.sidebar import Sidebar, SidebarBrand
from gigaxml.gui.widgets.sparkline import ProgressCurve
from gigaxml.gui.widgets.spin_box import SpinBox
from gigaxml.gui.widgets.stat_card import StatCard
from gigaxml.gui.widgets.toast import Toast, ToastHost
from gigaxml.gui.widgets.window_chrome import TopBar

__all__ = [
    "ComboBox",
    "EmptyState",
    "ErrorCard",
    "GroupedTabBar",
    "PageHeader",
    "PathLineEdit",
    "ProgressCurve",
    "SectionCard",
    "Sidebar",
    "SidebarBrand",
    "SpinBox",
    "StatCard",
    "Toast",
    "ToastHost",
    "TopBar",
    "copy_path_button",
    "make_button",
    "scrollable_content",
    "set_button_kind",
]
