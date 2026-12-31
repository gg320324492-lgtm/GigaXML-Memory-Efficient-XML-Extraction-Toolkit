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
    "muted": "#46595c",
    "dim": "#5c6f72",
    "acc": "#0f766e",
    "acc2": "#0b6f68",
    "acc_soft": "rgba(15, 118, 110, 0.12)",
    "acc_border": "rgba(15, 118, 110, 0.42)",
    "blue": "#3b82f6",
    "hover": "rgba(15, 118, 110, 0.06)",
    "warn": "#92400e",
    "warn_soft": "rgba(146, 64, 14, 0.12)",
    "bad": "#b42318",
    "bad_soft": "rgba(180, 35, 24, 0.12)",
    "danger": "#b42318",
    "danger_text": "#b42318",
    "on_acc": "#ffffff",
    "on_bad": "#ffffff",
    "on_danger": "#ffffff",
    "sel": "#0f766e",
    "sel_row": "rgba(15, 118, 110, 0.2)",
}

DARK: dict[str, str] = {
    "bg": "#0d1719",
    "card": "#122023",
    "card2": "#16272a",
    "line": "#213638",
    "line2": "#2d474a",
    "ink": "#e6f1f1",
    "muted": "#a9bdbd",
    "dim": "#7f9698",
    "acc": "#2dd4bf",
    "acc2": "#5eead4",
    "acc_soft": "rgba(45, 212, 191, 0.16)",
    "acc_border": "rgba(45, 212, 191, 0.5)",
    "blue": "#60a5fa",
    "hover": "rgba(45, 212, 191, 0.08)",
    "warn": "#f59e0b",
    "warn_soft": "rgba(245, 158, 11, 0.16)",
    "bad": "#f87171",
    "bad_soft": "rgba(248, 113, 113, 0.16)",
    "danger": "#dc2626",
    "danger_text": "#f87171",
    "on_acc": "#04120f",
    "on_bad": "#ffffff",
    "on_danger": "#ffffff",
    "sel": "#0f766e",
    "sel_row": "rgba(45, 212, 191, 0.22)",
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
    padding: 0;
    spacing: 2px;
    font-size: 12.5px;
}}
QMenuBar::item {{
    background: transparent;
    color: {muted};
    padding: 6px 12px;
    border-radius: 10px;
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
    min-width: 200px;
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
}}
QWidget#window_root, QWidget#content_column {{
    background: {bg};
}}
QWidget#sidebar {{
    background: {card};
    border-right: 1px solid {line};
}}
QWidget#sidebar_brand {{
    background: transparent;
}}
QFrame#sidebar_divider {{
    background: {line};
    border: none;
}}
QLabel#brand_giga, QLabel#brand_xml {{
    font-family: "Segoe UI", "Inter", "Microsoft YaHei", sans-serif;
    font-size: 20px;
    font-weight: 700;
}}
QLabel#brand_giga {{ color: {ink}; }}
QLabel#brand_xml {{ color: {acc}; }}
QLabel#sidebar_group {{
    color: {dim};
    font-size: 10px;
    font-weight: 700;
    padding: 8px 0 2px 12px;
}}
QPushButton#sidebar_item {{
    text-align: left;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 11px;
    padding: 7px 10px 7px 12px;
    color: {muted};
    font-weight: 500;
}}
QPushButton#sidebar_item:hover {{
    background: {hover};
    border-color: transparent;
    color: {ink};
}}
QPushButton#sidebar_item:pressed {{ background: {acc_soft}; }}
QPushButton#sidebar_item:checked {{
    background: {acc_soft};
    border-color: {acc_border};
    color: {acc};
    font-weight: 600;
}}
QWidget#top_bar {{
    background: {card};
    border-bottom: 1px solid {line};
}}
QFrame#top_bar_separator {{
    background: {line2};
    border: none;
}}
QToolButton#window_min, QToolButton#window_max, QToolButton#window_close {{
    background: transparent;
    border: 0;
    border-radius: 8px;
    color: {muted};
    font-size: 14px;
    padding: 0;
}}
QToolButton#window_min:hover, QToolButton#window_max:hover {{
    background: {hover};
    color: {ink};
}}
QToolButton#window_close:hover {{
    background: #e81123;
    color: #ffffff;
}}
QTabWidget {{
    background: transparent;
}}
QTabWidget::pane {{
    border: 1px solid {line};
    border-radius: 18px;
    background: {card};
    top: 0px;
    padding: 6px;
}}
QTabWidget#preview_tabs::pane {{
    border: 1px solid {line};
    border-radius: 12px;
    background: {card2};
    top: 0px;
    padding: 6px;
}}
QTabBar::tab {{
    background: transparent;
    color: {muted};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 5px 12px;
    margin: 0 4px 0 0;
    min-height: 18px;
}}
QTabBar::tab:hover:!selected {{ color: {ink}; background: {hover}; }}
QTabBar::tab:pressed {{ background: {acc_soft}; }}
QTabBar::tab:selected {{
    background: {acc_soft};
    border-color: {acc_border};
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
QLabel#field_message[state="error"], QLabel#batch_message[state="error"],
QLabel#result_headline[state="warning"], QLabel#history_headline[state="warning"] {{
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

QPushButton[kind="primary"] {{
    background: {ink};
    border: 1px solid {ink};
    color: {card};
    font-weight: 600;
}}
QPushButton[kind="primary"]:hover {{ background: {ink}; border-color: {acc}; color: {card}; }}
QPushButton[kind="primary"]:pressed {{ background: {acc}; border-color: {acc}; color: {on_acc}; }}
QPushButton[kind="primary"]:focus {{ border: 2px solid {acc}; padding: 7px 15px; }}
QPushButton[kind="primary"]:disabled {{
    background: {card2};
    border-color: {line};
    color: {dim};
}}
QPushButton[kind="accent"] {{
    background: {acc};
    border: 1px solid {acc};
    color: {on_acc};
    font-weight: 600;
}}
QPushButton[kind="accent"]:hover {{ background: {acc2}; border-color: {acc2}; color: {on_acc}; }}
QPushButton[kind="accent"]:pressed {{ background: {acc2}; border-color: {acc2}; }}
QPushButton[kind="accent"]:focus {{ border: 2px solid {acc2}; padding: 7px 15px; }}
QPushButton[kind="accent"]:disabled {{
    background: {card2};
    border-color: {line};
    color: {dim};
}}
QPushButton[kind="secondary"] {{
    background: {card};
    border: 1px solid {line2};
    color: {ink};
}}
QPushButton[kind="secondary"]:hover {{ border-color: {acc}; color: {acc}; }}
QPushButton[kind="secondary"]:pressed {{ background: {acc_soft}; border-color: {acc}; }}
QPushButton[kind="secondary"]:focus {{ border: 2px solid {acc}; padding: 7px 15px; }}
QPushButton[kind="secondary"]:disabled {{
    background: {card2};
    border-color: {line};
    color: {dim};
}}
QPushButton[kind="ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {muted};
}}
QPushButton[kind="ghost"]:hover {{ background: {hover}; color: {ink}; }}
QPushButton[kind="ghost"]:pressed {{ background: {acc_soft}; color: {acc}; }}
QPushButton[kind="ghost"]:focus {{ border: 1px solid {acc}; }}
QPushButton[kind="ghost"]:disabled {{
    background: transparent;
    border-color: transparent;
    color: {dim};
}}
QPushButton[kind="danger"] {{
    background: transparent;
    border: 1px solid {danger};
    color: {danger_text};
}}
QPushButton[kind="danger"]:hover {{
    background: {danger};
    border-color: {danger};
    color: {on_danger};
}}
QPushButton[kind="danger"]:pressed {{
    background: {danger};
    border-color: {danger};
    color: {on_danger};
}}
QPushButton[kind="danger"]:focus {{ border: 2px solid {danger_text}; padding: 7px 15px; }}
QPushButton[kind="danger"]:disabled {{
    background: {card2};
    border-color: {line};
    color: {dim};
}}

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
QSpinBox {{ padding-right: 26px; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{ border: 0; width: 0px; }}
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
QLineEdit[state="error"], QComboBox[state="error"], QCheckBox[state="error"],
QPlainTextEdit[state="error"] {{
    background-color: {bad_soft};
    border-color: {bad};
}}
QLineEdit[state="error"]:focus, QComboBox[state="error"]:focus {{
    border: 2px solid {bad};
    padding: 5px 9px;
}}
QLabel#field_error, QLabel#execution_error, QLabel#batch_error,
QLabel#field_row_hint, QLabel#error_title {{ color: {bad}; }}
QLabel#field_error, QLabel#execution_error, QLabel#batch_error,
QLabel#field_row_hint {{ font-size: 12px; }}
QFrame#error_card {{
    background: {bad_soft};
    border: 1px solid {bad};
    border-radius: 14px;
}}
QTextBrowser#error_detail {{
    background: transparent;
    border: 0;
    padding: 0;
    color: {ink};
}}
QPushButton#path_copy {{
    padding: 0;
    border-radius: 8px;
    color: {muted};
    font-size: 13px;
}}
QPushButton#path_copy:hover {{ color: {acc}; border-color: {acc}; }}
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
    background: {sel_row};
    color: {ink};
}}
QTableWidget#history_table::item:selected {{
    background: {sel_row};
    color: {ink};
}}
QHeaderView::section {{
    background: {card2};
    color: {muted};
    padding: 8px 6px;
    border: 0;
    border-bottom: 1px solid {line};
    font-size: 11px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {card2}; border: 0; border-bottom: 1px solid {line}; }}

QProgressBar {{
    border: 1px solid {line};
    border-radius: 6px;
    background: {card2};
    color: {muted};
    text-align: center;
    height: 10px;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {acc}, stop:0.55 {acc2}, stop:1 {blue});
    border-radius: 5px;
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

QFrame#section_card {{
    background: {card};
    border: 1px solid {line};
    border-radius: 20px;
}}
QLabel#section_card_title {{ color: {muted}; font-size: 11px; font-weight: 600; }}
QLabel#section_card_badge {{
    background: {acc_soft};
    color: {acc};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#section_card_badge[state="error"] {{ background: {bad_soft}; color: {bad}; }}
QLabel#section_card_badge[state="warning"] {{ background: {warn_soft}; color: {warn}; }}
QWidget#page_header {{ background: transparent; }}
QLabel#page_eyebrow {{ color: {acc}; font-size: 11px; font-weight: 600; }}
QLabel#page_title {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 30px;
    color: {ink};
}}
QLabel#page_description {{ color: {muted}; font-size: 13px; }}
QFrame#stat_card {{
    background: {card2};
    border: 1px solid {line};
    border-radius: 16px;
}}
QLabel#stat_label {{ color: {muted}; font-size: 11px; font-weight: 600; }}
QLabel#stat_value {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 28px;
    color: {ink};
}}
QLabel#stat_description {{ color: {dim}; font-size: 11.5px; }}
QFrame#toast {{
    background: {card};
    border: 1px solid {line};
    border-radius: 16px;
}}
QLabel#toast_title {{
    color: {ink};
    font-size: 13px;
    font-weight: 600;
}}
QLabel#toast_body {{
    color: {muted};
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei", monospace;
    font-size: 11px;
}}
QLabel#toast_hint {{ color: {dim}; font-size: 11.5px; }}
QPushButton#toast_action {{
    background: transparent;
    border: 0;
    border-radius: 8px;
    color: {acc};
    font-size: 11.5px;
    font-weight: 600;
    padding: 3px 8px;
}}
QPushButton#toast_action:hover {{ background: {hover}; }}
QPushButton#toast_action[state="warning"] {{ color: {warn}; }}
QPushButton#toast_action[state="error"] {{ color: {bad}; }}
QPushButton#toast_close {{
    background: transparent;
    border: 0;
    border-radius: 12px;
    color: {dim};
    font-size: 18px;
    padding: 0;
}}
QPushButton#toast_close:hover {{ color: {ink}; background: {hover}; }}
QFrame#hero_drop {{
    background: {card2};
    border: 1px dashed {line2};
    border-radius: 20px;
}}
QFrame#hero_drop[dragging="true"] {{ border-color: {acc}; background: {acc_soft}; }}
QLabel#hero_title {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 22px;
    color: {ink};
}}
QLabel#hero_description {{ color: {muted}; font-size: 12.5px; }}
QLabel#status_pill {{
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
    background: {acc_soft};
    color: {acc};
}}
QLabel#status_pill[state="success"] {{ background: {acc_soft}; color: {acc}; }}
QLabel#status_pill[state="running"] {{ background: {acc_soft}; color: {acc}; }}
QLabel#status_pill[state="warning"] {{ background: {warn_soft}; color: {warn}; }}
QLabel#status_pill[state="error"] {{ background: {bad_soft}; color: {bad}; }}
QLabel#status_pill[state="idle"] {{ background: {card2}; color: {muted}; }}
QLabel#progress_percent {{
    font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    font-size: 44px;
    color: {ink};
}}
QPlainTextEdit#execution_log {{
    font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
    font-size: 11.5px;
    background: {card2};
}}
QWidget#progress_curve {{ background: transparent; }}
QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QLabel#settings_saved_note {{ color: {acc}; font-size: 11.5px; }}
QLabel#status_dot {{ color: {dim}; font-size: 10px; }}
QLabel#status_dot[state="running"] {{ color: {acc}; }}
QLabel#status_dot[state="warning"] {{ color: {warn}; }}
QLabel#status_dot[state="error"] {{ color: {bad}; }}
QLabel#status_version {{ color: {dim}; }}
QLabel#status_tasks {{ color: {acc}; }}
QLabel#document_info {{ color: {muted}; font-size: 12.5px; }}
QLabel#document_validation {{ color: {muted}; font-size: 12px; }}
QLabel#document_validation[state="error"] {{ color: {bad}; }}
QLabel#hero_compact_hint {{ color: {muted}; font-size: 12px; }}
QLabel#drag_hint {{ color: {dim}; font-size: 11.5px; }}
QPushButton#history_actions {{ padding: 0; font-size: 14px; }}
QLabel#structure_status, QLabel#preview_status, QLabel#rejected_note {{ color: {muted}; }}

QMessageBox {{ background: {card}; }}
QMessageBox QLabel {{ color: {ink}; font-size: 13px; }}
QMessageBox QPushButton {{ min-width: 72px; padding: 8px 16px; }}
QMessageBox QPushButton:focus {{ border: 2px solid {acc}; padding: 7px 15px; }}
QMessageBox QPushButton:default {{
    background: {card};
    border: 2px solid {acc};
    color: {ink};
    padding: 7px 15px;
}}
QMessageBox QPushButton:default:hover {{ background: {hover}; border-color: {acc}; color: {acc}; }}
QMessageBox QPushButton[kind="primary"] {{
    background: {ink};
    border: 1px solid {ink};
    color: {card};
    font-weight: 600;
}}
QMessageBox QPushButton[kind="primary"]:hover {{
    background: {ink};
    border-color: {acc};
    color: {card};
}}
QMessageBox QPushButton[kind="primary"]:default {{
    background: {ink};
    border: 2px solid {acc2};
    color: {card};
    padding: 7px 15px;
}}
QMessageBox QPushButton[kind="primary"]:disabled {{
    background: {card2}; border-color: {line}; color: {dim};
}}
QMessageBox QPushButton[kind="danger"] {{
    background: transparent;
    border: 1px solid {danger};
    color: {danger_text};
}}
QMessageBox QPushButton[kind="danger"]:hover {{
    background: {danger}; border-color: {danger}; color: {on_danger};
}}
QMessageBox QPushButton[kind="danger"]:default {{
    background: transparent;
    border: 2px solid {danger_text};
    color: {danger_text};
    padding: 7px 15px;
}}
QMessageBox QPushButton[kind="danger"]:disabled {{
    background: {card2}; border-color: {line}; color: {dim};
}}
"""


def tokens(dark: bool = False) -> dict[str, str]:
    """Return the colour tokens for the light or dark palette."""
    return DARK if dark else LIGHT


def stylesheet(dark: bool = False) -> str:
    """Return the Qt Style Sheet for the light or dark palette."""
    return _TEMPLATE.format(**tokens(dark))
