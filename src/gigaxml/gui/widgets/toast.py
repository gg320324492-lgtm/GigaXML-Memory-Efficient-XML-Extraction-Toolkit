"""Top-right toast notifications with a short fade in and out.

At most three cards are visible at once; any further notifications wait in a queue and are
promoted when one of the visible cards is dismissed. Each card keeps the height its own
message needs, so a wrapped two-line message is never squeezed into a one-line strip.

Variant B layout: a soft status icon tile, a clear title, an optional monospaced body
(typically a path), an optional hint and an optional text action. Plain ``message`` calls
still work: messages shaped like ``title: body — hint`` are split into those three layers
while ``message_text()`` keeps returning the original string for status and tests.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QPropertyAnimation,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.theme import tokens
from gigaxml.workbench.i18n import tr

__all__ = ["Toast", "ToastHost"]

_FADE_MS = 200
_DEFAULT_MS = 3500
_MAX_VISIBLE = 3
_MARGIN = 22
_WIDTH = 400

_STATE_TOKENS = {
    "success": ("acc", "acc_soft"),
    "info": ("blue", None),
    "warning": ("warn", "warn_soft"),
    "error": ("bad", "bad_soft"),
}


def _qcolor(value: str) -> QColor:
    text = value.strip()
    if text.startswith("rgba"):
        parts = text[text.index("(") + 1 : text.index(")")].split(",")
        return QColor(
            int(float(parts[0])),
            int(float(parts[1])),
            int(float(parts[2])),
            round(float(parts[3]) * 255),
        )
    return QColor(text)


def _sentence(text: str) -> str:
    text = text.strip()
    if text and "a" <= text[0] <= "z":
        return text[0].upper() + text[1:]
    return text


def _split_message(message: str) -> tuple[str, str, str]:
    """Split ``title: body — hint`` into its display layers.

    Only the first colon followed by a space (or the full-width colon) is treated as the
    title separator, and a drive-letter colon is left alone. Anything that does not look
    like that stays a single title.
    """
    text = message.strip()
    head = text
    hint = ""
    if " — " in text:
        head, hint = text.split(" — ", 1)
    title = head
    body = ""
    for separator in ("：", ": "):
        if separator not in head:
            continue
        left, right = head.split(separator, 1)
        if separator == ": " and (not left.strip() or left.rstrip().endswith("\\")):
            continue
        if left.strip() and right.strip():
            title, body = left.strip(), right.strip()
            break
    return _sentence(title), body, _sentence(hint)


class ToastIcon(QWidget):
    """A painted 36px rounded status tile (no external assets)."""

    def __init__(self, state: str, dark: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state if state in _STATE_TOKENS else "success"
        self._dark = dark
        self.setObjectName("toast_icon")
        self.setFixedSize(36, 36)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def state_name(self) -> str:
        return self._state

    def set_dark(self, dark: bool) -> None:
        if dark == self._dark:
            return
        self._dark = dark
        self.update()

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        del event
        palette = tokens(self._dark)
        key, soft_key = _STATE_TOKENS[self._state]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = float(self.width())
        height = float(self.height())
        if soft_key is not None:
            fill = _qcolor(palette[soft_key])
        else:
            fill = QColor(palette[key])
            fill.setAlpha(41 if self._dark else 31)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(0, 0, width, height, 11, 11)
        color = QColor(palette[key])
        pen = QPen(
            color,
            max(2.0, width * 0.07),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._state == "success":
            path = QPainterPath()
            path.moveTo(width * 0.30, height * 0.52)
            path.lineTo(width * 0.44, height * 0.66)
            path.lineTo(width * 0.71, height * 0.35)
            painter.drawPath(path)
        elif self._state == "info":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(width * 0.5, height * 0.31), width * 0.05, width * 0.05)
            painter.setPen(pen)
            painter.drawLine(
                QPointF(width * 0.5, height * 0.45), QPointF(width * 0.5, height * 0.72)
            )
        elif self._state == "warning":
            painter.drawLine(
                QPointF(width * 0.5, height * 0.27), QPointF(width * 0.5, height * 0.57)
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(width * 0.5, height * 0.72), width * 0.05, width * 0.05)
        else:
            painter.drawLine(
                QPointF(width * 0.32, height * 0.32), QPointF(width * 0.68, height * 0.68)
            )
            painter.drawLine(
                QPointF(width * 0.68, height * 0.32), QPointF(width * 0.32, height * 0.68)
            )


class Toast(QFrame):
    """One notification card."""

    closed = Signal(object)

    def __init__(
        self,
        message: str,
        state: str = "success",
        parent: QWidget | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        hint: str | None = None,
        action_text: str | None = None,
        action_callback: Callable[[], None] | None = None,
        dark: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setProperty("state", state)
        self._message = message
        self._dark = dark
        self._action_callback = action_callback
        if title is None:
            auto_title, auto_body, auto_hint = _split_message(message)
            title = auto_title
            if body is None:
                body = auto_body
            if hint is None:
                hint = auto_hint
        self._title_text = title or ""
        self._body_text = body or ""
        self._hint_text = hint or ""
        self._action_text = action_text or ""

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 12, 12)
        layout.setSpacing(12)

        self._icon = ToastIcon(state, dark, self)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self._title = QLabel(self._title_text, self)
        self._title.setObjectName("toast_title")
        self._title.setWordWrap(True)
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        header.addWidget(self._title, 1, Qt.AlignmentFlag.AlignVCenter)

        self._close = QPushButton("\u00d7", self)
        self._close.setObjectName("toast_close")
        self._close.setFixedSize(24, 24)
        self._close.setToolTip(tr("Dismiss"))
        self._close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close.clicked.connect(lambda: self.closed.emit(self))
        header.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(header)

        self._body = QLabel(self._body_text, self)
        self._body.setObjectName("toast_body")
        self._body.setWordWrap(True)
        self._body.setTextFormat(Qt.TextFormat.PlainText)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        if not self._body_text:
            self._body.hide()
        column.addWidget(self._body)

        self._hint = QLabel(self._hint_text, self)
        self._hint.setObjectName("toast_hint")
        self._hint.setWordWrap(True)
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        self._hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        if not self._hint_text:
            self._hint.hide()

        self._action = QPushButton(self._action_text, self)
        self._action.setObjectName("toast_action")
        self._action.setProperty("state", state)
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action.clicked.connect(self._trigger_action)
        if not self._action_text:
            self._action.hide()

        if self._hint_text or self._action_text:
            footer = QHBoxLayout()
            footer.setContentsMargins(0, 2, 0, 0)
            footer.setSpacing(8)
            if self._hint_text:
                footer.addWidget(self._hint, 1, Qt.AlignmentFlag.AlignVCenter)
            else:
                footer.addStretch(1)
            if self._action_text:
                footer.addWidget(self._action, 0, Qt.AlignmentFlag.AlignVCenter)
            column.addLayout(footer)

        layout.addLayout(column, 1)

    def _trigger_action(self) -> None:
        callback = self._action_callback
        if callback is not None:
            callback()
        self.closed.emit(self)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self._icon.set_dark(dark)

    def message_text(self) -> str:
        return self._message

    def title_text(self) -> str:
        return self._title_text

    def body_text(self) -> str:
        return self._body_text

    def hint_text(self) -> str:
        return self._hint_text

    def state_name(self) -> str:
        return str(self.property("state") or "success")

    def close_button(self) -> QPushButton:
        return self._close

    def action_button(self) -> QPushButton:
        return self._action

    def icon_widget(self) -> ToastIcon:
        return self._icon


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
        self._dark = False
        self.hide()
        parent.installEventFilter(self)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        for toast in self._toasts:
            toast.set_dark(dark)
        for toast, _duration in self._pending:
            toast.set_dark(dark)

    def show_toast(
        self,
        message: str,
        state: str = "success",
        duration_ms: int = _DEFAULT_MS,
        *,
        title: str | None = None,
        body: str | None = None,
        hint: str | None = None,
        action_text: str | None = None,
        action_callback: Callable[[], None] | None = None,
    ) -> Toast:
        toast = Toast(
            message,
            state,
            self,
            title=title,
            body=body,
            hint=hint,
            action_text=action_text,
            action_callback=action_callback,
            dark=self._dark,
        )
        toast.hide()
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
            toast.show()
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

    def dismiss_non_errors(self) -> None:
        """Drop older success/info cards so an error is the only thing in the way."""
        for toast, _duration in list(self._pending):
            if toast.state_name() != "error":
                self._pending = [entry for entry in self._pending if entry[0] is not toast]
                toast.setParent(None)
                toast.deleteLater()
        for toast in list(self._toasts):
            if toast.state_name() != "error":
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
        width = min(_WIDTH, max(240, parent.width() - 44))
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
