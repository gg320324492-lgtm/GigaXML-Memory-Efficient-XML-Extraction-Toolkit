"""Top-right toast notifications with a short fade in and out.

At most three cards are visible at once; any further notifications wait in a queue and are
promoted when one of the visible cards is dismissed. Each card keeps the height its own
message needs, so a wrapped two-line message is never squeezed into a one-line strip.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gigaxml.workbench.i18n import tr

__all__ = ["Toast", "ToastHost"]

_FADE_MS = 200
_DEFAULT_MS = 3500
_MAX_VISIBLE = 3
_MARGIN = 22


class Toast(QFrame):
    """One notification card."""

    closed = Signal(object)

    def __init__(self, message: str, state: str = "success", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setProperty("state", state)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._bar = QFrame(self)
        self._bar.setObjectName("toast_bar")
        self._bar.setProperty("state", state)
        self._bar.setFixedWidth(3)
        layout.addWidget(self._bar)

        self._message = QLabel(message, self)
        self._message.setObjectName("toast_message")
        self._message.setWordWrap(True)
        self._message.setMaximumWidth(320)
        self._message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._message, 1)

        self._close = QPushButton("\u00d7", self)
        self._close.setObjectName("toast_close")
        self._close.setFixedSize(26, 26)
        self._close.setToolTip(tr("Dismiss"))
        self._close.clicked.connect(lambda: self.closed.emit(self))
        layout.addWidget(self._close)

    def message_text(self) -> str:
        return self._message.text()

    def state_name(self) -> str:
        return str(self.property("state") or "success")

    def close_button(self) -> QPushButton:
        return self._close


class ToastHost(QWidget):
    """Owns the toast stack and keeps it pinned to the parent's top-right corner."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast_host")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self._toasts: list[Toast] = []
        self._pending: list[tuple[Toast, int]] = []
        self._timers: dict[Toast, QTimer] = {}
        self._animations: list[QPropertyAnimation] = []
        self.hide()
        parent.installEventFilter(self)

    def show_toast(
        self, message: str, state: str = "success", duration_ms: int = _DEFAULT_MS
    ) -> Toast:
        toast = Toast(message, state, self)
        toast.closed.connect(self._remove_toast)
        self._pending.append((toast, duration_ms))
        self._promote()
        return toast

    def _promote(self) -> None:
        while len(self._toasts) < _MAX_VISIBLE and self._pending:
            toast, duration_ms = self._pending.pop(0)
            toast.setParent(self)
            self._layout.addWidget(toast, 0, Qt.AlignmentFlag.AlignRight)
            self._toasts.append(toast)
            self._position()
            self.show()
            self.raise_()
            self._animate_opacity(toast, 0.0, 1.0)
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda item=toast: self._dismiss(item))
            timer.start(max(0, duration_ms))
            self._timers[toast] = timer
        if not self._toasts and not self._pending:
            self.hide()

    def _animate_opacity(self, toast: Toast, start: float, end: float) -> QPropertyAnimation:
        effect = toast.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(toast)
            toast.setGraphicsEffect(effect)
        effect.setOpacity(start)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(_FADE_MS)
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda item=animation: self._forget_animation(item))
        self._animations.append(animation)
        animation.start()
        return animation

    def _forget_animation(self, animation: QPropertyAnimation) -> None:
        if animation in self._animations:
            self._animations.remove(animation)

    def _dismiss(self, toast: Toast) -> None:
        if toast not in self._toasts:
            return
        timer = self._timers.pop(toast, None)
        if timer is not None:
            timer.stop()
        animation = self._animate_opacity(toast, 1.0, 0.0)
        animation.finished.connect(lambda item=toast: self._remove_toast(item))

    def _remove_toast(self, toast: Toast) -> None:
        if toast in self._pending:
            self._pending = [entry for entry in self._pending if entry[0] is not toast]
            toast.setParent(None)
            toast.deleteLater()
            return
        if toast not in self._toasts:
            return
        timer = self._timers.pop(toast, None)
        if timer is not None:
            timer.stop()
        effect = toast.graphicsEffect()
        for animation in list(self._animations):
            if animation.targetObject() is effect:
                animation.stop()
                self._forget_animation(animation)
        self._toasts.remove(toast)
        toast.setParent(None)
        toast.deleteLater()
        if self._pending:
            self._promote()
        if not self._toasts:
            self.hide()
        else:
            self._position()

    def clear(self) -> None:
        for animation in list(self._animations):
            animation.stop()
        self._animations.clear()
        for toast, _duration in list(self._pending):
            toast.setParent(None)
            toast.deleteLater()
        self._pending.clear()
        for toast in list(self._toasts):
            self._remove_toast(toast)

    def toasts(self) -> tuple[Toast, ...]:
        return tuple(self._toasts)

    def pending_toasts(self) -> tuple[Toast, ...]:
        return tuple(toast for toast, _duration in self._pending)

    def last_message(self) -> str:
        if self._toasts:
            return self._toasts[-1].message_text()
        if self._pending:
            return self._pending[-1][0].message_text()
        return ""

    def reposition(self) -> None:
        self._position()

    def _position(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        width = min(360, max(240, parent.width() - 44))
        self.setFixedWidth(width)
        heights: list[int] = []
        for toast in self._toasts:
            toast.setFixedWidth(width)
            layout = toast.layout()
            if layout is not None:
                layout.activate()
            height = max(44, toast.sizeHint().height())
            toast.setFixedHeight(height)
            heights.append(height)
        spacing = self._layout.spacing() * max(0, len(heights) - 1)
        total = max(44, sum(heights) + spacing)
        self._layout.activate()
        self.setFixedSize(width, total)
        self.setGeometry(parent.width() - width - _MARGIN, _MARGIN, width, total)
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt naming)
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._position()
        return super().eventFilter(watched, event)
