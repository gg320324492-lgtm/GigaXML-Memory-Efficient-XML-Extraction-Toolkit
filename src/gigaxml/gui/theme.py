"""The desktop application's visual theme.

One stylesheet for both the light and the dark palette. The light tokens are the same
ones the web workbench uses (``web/static/src/styles.css``): the cool white canvas
``#f6f9f9``, white cards with hairline ``#e3ecec`` borders, the teal ``#0d9488`` accent and
the teal-to-blue gradient. The typographic restraint follows the editorial gallery
variant: serif headings, hairline rules and almost no shadow.

Nothing here imports Qt. The module is a pair of token tables and a pure function that
renders them into Qt Style Sheets syntax, so it can be exercised without a display.
"""

from __future__ import annotations

LIGHT: dict[str, str] = {
    "bg": "#f6f9f9",
    "card": "#ffffff",
    "card2": "#fbfdfd",
    "line": "#e3ecec",
    "line2": "#cfdcdc",
    "ink": "#0f1c1e",
    "muted": "#5c6f72",
    "dim": "#8a9a9c",
    "acc": "#0d9488",
    "acc2": "#14b8a6",
    "acc_soft": "rgba(20, 184, 166, 0.12)",
    "acc_border": "rgba(13, 148, 136, 0.42)",
    "blue": "#3b82f6",
    "hover": "rgba(13, 148, 136, 0.06)",
    "warn": "#b45309",
    "bad": "#c0392b",
    "bad_soft": "rgba(192, 57, 43, 0.12)",
    "on_acc": "#ffffff",
    "sel": "#0d9488",
}

DARK: dict[str, str] = {
    "bg": "#0d1719",
    "card": "#122023",
    "card2": "#16272a",
    "line": "#213638",
    "line2": "#2d474a",
    "ink": "#e6f1f1",
    "muted": "#93a8aa",
    "dim": "#6c8385",
    "acc": "#2dd4bf",
    "acc2": "#5eead4",
    "acc_soft": "rgba(45, 212, 191, 0.16)",
    "acc_border": "rgba(45, 212, 191, 0.5)",
    "blue": "#60a5fa",
    "hover": "rgba(45, 212, 191, 0.08)",
    "warn": "#f59e0b",
    "bad": "#f87171",
    "bad_soft": "rgba(248, 113, 113, 0.16)",
    "on_acc": "#04120f",
    "sel": "#0f766e",
}

_TEMPLATE = """
* {{ outline: 0; }}
QWidget {{
    font-family: "Inter", "Segoe UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
    color: {ink};
}}
QMainWindow, QDialog {{ background: {bg}; }}
QMenuBar {{
    background: transparent;
    color: {muted};
    border: 0;
    padding: 10px 14px 2px 14px;
    spacing: 2px;
    font-size: 12.5px;
}}
QMenuBar::item {{
    background: transparent;
    color: {muted};
    padding: 6px 12px;
    border-radius: 12px;
}}
QMenuBar::item:selected, QMenuBar::item:pressed {{
    background: {acc_soft};
    color: {acc};
}}
QMenu {{
    background: {card};
    border: 1px solid {line};
    border-radius: 14px;
    padding: 8px;
    margin: 2px 0 0 0;
}}
QMenu::item {{
    padding: 8px 28px 8px 14px;
    border-radius: 9px;
    color: {ink};
    background: transparent;
}}
QMenu::item:selected {{
    background: {acc_soft};
    color: {acc};
}}
QMenu::item:disabled {{ color: {dim}; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 6px 8px; }}
QMenu::icon {{ padding-left: 8px; }}

QLabel#brand_mark {{
    background: transparent;
    margin: 0 8px 4px 4px;
}}
QTabWidget::pane {{
    border: 1px solid {line};
    border-radius: 18px;
    background: {card};
    top: -1px;
    padding: 6px;
}}
QTabBar::tab {{
    background: transparent;
    color: {muted};
    border: 1px solid transparent;
    border-bottom: 3px solid transparent;
    border-radius: 14px;
    padding: 8px 14px;
    margin: 0 2px 6px 2px;
}}
QTabBar::tab:hover:!selected {{ color: {ink}; background: {hover}; }}
QTabBar::tab:pressed {{ background: {acc_soft}; }}
QTabBar::tab:selected {{
    background: {acc_soft};
    border-color: {acc_border};
    border-bottom: 3px solid {acc};
    color: {acc};
    font-weight: 600;
}}
QTabBar::tab:selected:hover {{ background: {acc_soft}; color: {acc}; }}
QTabBar::tab:focus {{ border-color: {acc_border}; }}
QTabBar::tab:disabled {{ color: {dim}; }}

QGroupBox {{
    border: 1px solid {line};
    border-radius: 16px;
    margin-top: 20px;
    padding: 16px 16px 14px 16px;
    background: {card};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    padding: 0 6px;
    color: {muted};
    font-size: 11px;
    font-weight: 600;
}}
QLabel {{ background: transparent; }}
QLabel#section_title, QLabel#headline {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 20px;
    color: {ink};
}}
QLabel#field_message[state="error"], QLabel#result_headline[state="warning"],
QLabel#history_headline[state="warning"] {{
    color: {bad};
}}

QPushButton {{
    background: {card};
    border: 1px solid {line2};
    border-radius: 14px;
    padding: 8px 16px;
    color: {ink};
    font-weight: 500;
}}
QPushButton:hover {{ border-color: {acc}; color: {acc}; }}
QPushButton:pressed {{ background: {acc_soft}; border-color: {acc}; }}
QPushButton:focus {{ border: 2px solid {acc}; padding: 7px 15px; }}
QPushButton:checked {{ background: {acc_soft}; border-color: {acc}; color: {acc}; }}
QPushButton:disabled {{ color: {dim}; background: {card2}; border-color: {line}; }}
QPushButton:default {{ background: {acc}; border-color: {acc}; color: {on_acc}; }}
QPushButton:default:hover {{ background: {acc2}; border-color: {acc2}; color: {on_acc}; }}
QPushButton:default:pressed {{ background: {acc2}; border-color: {acc2}; }}
QPushButton:default:focus {{ border: 2px solid {acc2}; padding: 7px 15px; }}
QPushButton:default:disabled {{ background: {card2}; color: {dim}; border-color: {line}; }}
QPushButton#empty_state_action {{
    background: {acc};
    border-color: {acc};
    color: {on_acc};
    padding: 9px 20px;
}}
QPushButton#empty_state_action:hover {{ background: {acc2}; border-color: {acc2}; }}
QPushButton#empty_state_action:pressed {{ background: {acc2}; border-color: {acc2}; }}
QPushButton#empty_state_action:focus {{ border: 2px solid {acc2}; padding: 8px 19px; }}

QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 6px 10px;
    color: {muted};
}}
QToolButton:hover {{ background: {hover}; color: {ink}; }}
QToolButton:pressed {{ background: {acc_soft}; color: {acc}; }}
QToolButton:focus {{ border-color: {acc}; }}
QToolButton:disabled {{ color: {dim}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit,
QTextEdit, QPlainTextEdit, QTextBrowser {{
    background: {card2};
    border: 1px solid {line};
    border-radius: 10px;
    padding: 6px 10px;
    color: {ink};
    selection-background-color: {sel};
    selection-color: #ffffff;
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QDateEdit:hover, QTimeEdit:hover {{
    border-color: {line2};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QTimeEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QTextBrowser:focus {{
    border: 2px solid {acc};
    padding: 5px 9px;
    background: {card};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QTextEdit:disabled, QPlainTextEdit:disabled {{ color: {dim}; background: {card2}; }}
QLineEdit[state="error"], QComboBox[state="error"], QCheckBox[state="error"] {{
    background-color: {bad_soft};
    border-color: {bad};
}}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {card};
    border: 1px solid {line};
    border-radius: 8px;
    selection-background-color: {acc_soft};
    selection-color: {acc};
}}

QTableView, QTableWidget, QTreeView, QListView {{
    background: {card};
    alternate-background-color: {card2};
    border: 1px solid {line};
    border-radius: 14px;
    gridline-color: {line};
    selection-background-color: {acc_soft};
    selection-color: {ink};
}}
QTableView::item, QListView::item, QTreeView::item {{ padding: 4px 6px; }}
QTableView::item:hover, QTableWidget::item:hover {{ background: {hover}; }}
QTableView::item:selected, QTableWidget::item:selected {{
    background: {acc_soft};
    color: {ink};
}}
QHeaderView::section {{
    background: {card2};
    color: {muted};
    padding: 8px 10px;
    border: 0;
    border-bottom: 1px solid {line};
    font-size: 11px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {card2}; border: 0; border-bottom: 1px solid {line}; }}

QProgressBar {{
    border: 1px solid {line};
    border-radius: 8px;
    background: {card2};
    color: {muted};
    text-align: center;
    height: 14px;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {acc}, stop:0.55 {acc2}, stop:1 {blue});
    border-radius: 7px;
}}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {line2}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {acc}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {line2}; border-radius: 4px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {acc}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: {line}; }}
QStatusBar {{
    background: transparent;
    color: {muted};
    border: 0;
    border-top: 1px solid {line};
    padding: 2px 14px;
    font-size: 12px;
    min-height: 28px;
}}
QStatusBar::item {{ border: 0; }}
QStatusBar QLabel {{ color: {muted}; padding: 2px 6px; }}
QSizeGrip {{ width: 0; height: 0; }}
QToolTip {{
    background: {ink};
    color: {card};
    border: 1px solid {line2};
    padding: 5px 8px;
}}
QCheckBox, QRadioButton {{ color: {ink}; spacing: 8px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {line2};
    background: {card};
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {acc}; }}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {acc};
    border-color: {acc};
}}

QWidget#empty_state {{ background: transparent; }}
QLabel#empty_state_icon {{
    background: {acc_soft};
    border: 1px solid {acc_border};
    border-radius: 26px;
}}
QLabel#empty_state_title {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 16px;
    font-weight: 600;
    color: {ink};
}}
QLabel#empty_state_description {{ color: {muted}; font-size: 12.5px; }}
QLabel#empty_state_hint {{ color: {dim}; font-size: 11.5px; }}

QMessageBox {{ background: {bg}; }}
QMessageBox QLabel {{ color: {ink}; }}
"""


def tokens(dark: bool = False) -> dict[str, str]:
    """Return the colour tokens for the light or dark palette."""
    return DARK if dark else LIGHT


def stylesheet(dark: bool = False) -> str:
    """Return the Qt Style Sheet for the light or dark palette."""
    return _TEMPLATE.format(**tokens(dark))
