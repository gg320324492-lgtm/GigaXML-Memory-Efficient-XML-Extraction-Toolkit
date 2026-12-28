"""A scrollable page body so tall pages stay usable on small or scaled screens."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

__all__ = ["scrollable_content"]


def scrollable_content(panel: QWidget, name: str) -> tuple[QScrollArea, QWidget]:
    """Wrap a panel's content in a frameless scroll area and return both parts.

    The content widget is what the panel lays out; the scroll area is what lets the page
    shrink below its natural height instead of forcing the whole window taller than the
    screen. ``name`` gives the two objects stable object names for QSS and tests.
    """
    outer = QVBoxLayout(panel)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    scroll = QScrollArea(panel)
    scroll.setObjectName(f"{name}_scroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    content = QWidget(scroll)
    content.setObjectName(f"{name}_content")
    scroll.setWidget(content)
    outer.addWidget(scroll)
    return scroll, content
