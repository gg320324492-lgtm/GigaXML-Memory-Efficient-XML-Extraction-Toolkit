"""The frameless window's custom top bar and the Win32 hit-test helpers.

The window draws its own title area so the GX brand lives in one place (the sidebar)
instead of appearing once in the system title bar and again in the app. The top bar
carries the menus and the minimise/maximise/close buttons; dragging it moves the window
and double-clicking toggles maximised.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenuBar, QToolButton, QWidget

from gigaxml.workbench.i18n import tr

__all__ = [
    "HTBOTTOM",
    "HTBOTTOMLEFT",
    "HTBOTTOMRIGHT",
    "HTLEFT",
    "HTRIGHT",
    "HTTOP",
    "HTTOPLEFT",
    "HTTOPRIGHT",
    "WS_POPUP",
    "WS_THICKFRAME",
    "TopBar",
    "enable_native_resize",
    "resizable_frame_style",
    "start_window_move",
    "toggle_maximized",
    "windows_hit_test",
]

HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

#: Win32 window style bits needed for a frameless window to be resizable.
GWL_STYLE = -16
WS_POPUP = 0x80000000
WS_THICKFRAME = 0x00040000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020


def windows_hit_test(x: int, y: int, width: int, height: int, border: int = 6) -> int | None:
    """Which Win32 resize border a client point is on, or ``None`` in the middle.

    Separated from the native event handler so the edge arithmetic is testable without a
    window manager: an off-by-one here turns the window edges into dead pixels.
    """
    left = x < border
    right = x >= width - border
    top = y < border
    bottom = y >= height - border
    if top and left:
        return HTTOPLEFT
    if top and right:
        return HTTOPRIGHT
    if bottom and left:
        return HTBOTTOMLEFT
    if bottom and right:
        return HTBOTTOMRIGHT
    if left:
        return HTLEFT
    if right:
        return HTRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return None


def resizable_frame_style(style: int) -> int:
    """The style bits that make a frameless popup accept native edge resizing.

    ``FramelessWindowHint`` creates a ``WS_POPUP`` window without ``WS_THICKFRAME``.
    ``WM_NCHITTEST`` can report ``HTRIGHT`` all day, but Windows only performs the
    resize when the window style says it is resizable.
    """
    return (style | WS_THICKFRAME) & ~WS_POPUP


def enable_native_resize(window: QWidget) -> bool:
    """Give a frameless top-level window ``WS_THICKFRAME`` so edge dragging resizes it.

    The custom hit-test still supplies the resize borders and the title bar stays gone;
    only the style bit that permits resizing is added.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(window.winId())
        if not hwnd:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_style = user32.GetWindowLongPtrW
        get_style.argtypes = [wintypes.HWND, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style = user32.SetWindowLongPtrW
        set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t
        style = int(get_style(hwnd, GWL_STYLE))
        new_style = resizable_frame_style(style)
        if new_style == style:
            return True
        set_style(hwnd, GWL_STYLE, new_style)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = wintypes.BOOL
        set_window_pos(
            hwnd,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def start_window_move(widget: QWidget) -> bool:
    """Ask the window manager to move the window with the pointer."""
    handle = widget.window().windowHandle()
    if handle is None:
        return False
    try:
        return bool(handle.startSystemMove())
    except (AttributeError, RuntimeError):
        return False


def toggle_maximized(widget: QWidget) -> None:
    """Toggle the window between maximised and its previous normal size."""
    window = widget.window()
    if window.isMaximized():
        window.showNormal()
    else:
        window.showMaximized()


class TopBar(QWidget):
    """The right-hand title strip: menus, a hairline, and the window buttons."""

    minimize_requested = Signal()
    maximize_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("top_bar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(46)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(2)
        layout.addStretch(1)
        self._layout = layout
        self._menu_bar: QMenuBar | None = None

        self._separator = QFrame(self)
        self._separator.setObjectName("top_bar_separator")
        self._separator.setFixedSize(1, 20)
        layout.addWidget(self._separator)
        layout.addSpacing(6)

        self._minimize = self._button("\u2013", "window_min", tr("Minimize"))
        self._minimize.clicked.connect(self.minimize_requested.emit)
        layout.addWidget(self._minimize)

        self._maximize = self._button("\u25a1", "window_max", tr("Maximize"))
        self._maximize.clicked.connect(self.maximize_requested.emit)
        layout.addWidget(self._maximize)

        self._close = self._button("\u2715", "window_close", tr("Close"))
        self._close.clicked.connect(self.close_requested.emit)
        layout.addWidget(self._close)

    def _button(self, glyph: str, name: str, tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName(name)
        button.setText(glyph)
        button.setToolTip(tooltip)
        button.setFixedSize(36, 30)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def set_menu_bar(self, menu_bar: QMenuBar) -> None:
        """Insert the window's menu bar before the separator and window buttons."""
        self._menu_bar = menu_bar
        menu_bar.setParent(self)
        menu_bar.setNativeMenuBar(False)
        self._layout.insertWidget(1, menu_bar, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_maximized(self, maximized: bool) -> None:
        self._maximize.setText("\u2750" if maximized else "\u25a1")
        self._maximize.setToolTip(tr("Restore") if maximized else tr("Maximize"))

    def menu_bar(self) -> QMenuBar | None:
        return self._menu_bar

    def minimize_button(self) -> QToolButton:
        return self._minimize

    def maximize_button(self) -> QToolButton:
        return self._maximize

    def close_button(self) -> QToolButton:
        return self._close

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton:
            start_window_move(self)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton:
            toggle_maximized(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
