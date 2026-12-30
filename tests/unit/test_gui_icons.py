"""The QPainter icon set: every tab and empty state draws a distinct, non-empty mark."""

from __future__ import annotations

import hashlib
import sys

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from gigaxml.gui.icons import (
    EMPTY_STATE_ICONS,
    TAB_ICON_NAMES,
    icon,
    icon_pixmap,
    tab_icon,
)


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


def _digest(pixmap) -> str:  # noqa: ANN001
    image = pixmap.toImage()
    bits = bytes(image.constBits())
    return hashlib.sha256(bits).hexdigest()


def test_the_eight_tab_icon_names_are_unique(app: QApplication) -> None:
    del app
    assert len(TAB_ICON_NAMES) == 8
    assert len(set(TAB_ICON_NAMES)) == 8


def test_every_icon_draws_a_non_empty_pixmap(app: QApplication) -> None:
    del app
    for name in (*TAB_ICON_NAMES, *EMPTY_STATE_ICONS):
        pixmap = icon_pixmap(name, 20, "#0d9488")
        assert not pixmap.isNull(), name
        assert pixmap.width() == 40 and pixmap.height() == 40, name
        image = pixmap.toImage()
        assert any(
            image.pixelColor(x, y).alpha() > 0
            for x in range(image.width())
            for y in range(image.height())
        ), f"{name} drew nothing"


def test_icons_are_distinct(app: QApplication) -> None:
    del app
    digests = {
        name: _digest(icon_pixmap(name, 20, "#0d9488"))
        for name in (*TAB_ICON_NAMES, *EMPTY_STATE_ICONS)
    }
    assert len(set(digests.values())) == len(digests)


def test_an_unknown_icon_is_refused(app: QApplication) -> None:
    del app
    with pytest.raises(KeyError, match="unknown icon"):
        icon_pixmap("not-an-icon")


def test_tab_icon_has_selected_and_disabled_variants(app: QApplication) -> None:
    del app
    light = tab_icon("document", dark=False)
    dark = tab_icon("document", dark=True)
    assert not light.isNull() and not dark.isNull()
    assert light.availableSizes()
    normal = light.pixmap(18, QIcon.Mode.Normal, QIcon.State.Off)
    selected = light.pixmap(18, QIcon.Mode.Normal, QIcon.State.On)
    disabled = light.pixmap(18, QIcon.Mode.Disabled, QIcon.State.Off)
    assert _digest(normal) != _digest(selected)
    assert _digest(normal) != _digest(disabled)
    assert _digest(light.pixmap(18, QIcon.Mode.Normal, QIcon.State.On)) != _digest(
        dark.pixmap(18, QIcon.Mode.Normal, QIcon.State.On)
    )


def test_icon_returns_a_qicon(app: QApplication) -> None:
    del app
    assert not icon("preview").isNull()


def test_the_brand_mark_is_the_gx_tile(app: QApplication) -> None:
    del app
    from gigaxml.gui.logo import logo_icon, logo_pixmap

    icon = logo_icon()
    assert not icon.isNull()
    assert len(icon.availableSizes()) >= 6

    image = logo_pixmap(64).toImage()
    assert image.pixelColor(0, 0).alpha() == 0
    opaque = [
        image.pixelColor(x, y)
        for x in range(0, image.width(), 8)
        for y in range(0, image.height(), 8)
        if image.pixelColor(x, y).alpha() == 255
    ]
    assert opaque
    assert any(colour.green() > colour.red() and colour.green() > 100 for colour in opaque)
    assert any(colour.blue() > colour.red() and colour.blue() > 120 for colour in opaque)
