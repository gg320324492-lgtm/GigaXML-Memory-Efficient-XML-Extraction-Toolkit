"""Small button helpers that keep the visual hierarchy in one place."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QWidget

from gigaxml.gui.icons import icon

__all__ = ["make_button", "set_button_kind"]

_KINDS = frozenset({"primary", "accent", "secondary", "ghost", "danger"})


def set_button_kind(button: QPushButton, kind: str) -> QPushButton:
    """Set the dynamic ``kind`` property and repolish the button."""
    button.setProperty("kind", kind if kind in _KINDS else "secondary")
    button.style().unpolish(button)
    button.style().polish(button)
    return button


def make_button(
    text: str,
    parent: QWidget | None = None,
    *,
    kind: str = "secondary",
    icon_name: str | None = None,
    tooltip: str = "",
) -> QPushButton:
    """Create a styled button with an optional line icon."""
    button = QPushButton(text, parent)
    set_button_kind(button, kind)
    if icon_name:
        button.setIcon(icon(icon_name, 16))
    if tooltip:
        button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button
