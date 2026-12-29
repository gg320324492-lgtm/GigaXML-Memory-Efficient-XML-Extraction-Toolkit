"""The settings panel: the four preferences, and the fact that they are remembered.

**What this panel is for.** The store in `settings.py` is what makes a preference survive a
restart; this is the surface that lets a user set one. It reads once when it is built and
writes on every change, so there is no Save button to forget to press -- a preference that
needs saving is a preference people lose.

**It owns no timers and no child processes.** Nothing here starts anything; it edits a JSON
file. `shutdown()` exists anyway, because a panel without one is the mistake the twenty-eight
round quality line was spent on, and "this one does not need it" is exactly the reasoning
that produced that bug.
"""

from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.widgets import ComboBox, PageHeader, SectionCard, SpinBox, scrollable_content
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.settings import (
    FORMATS,
    LANGUAGES,
    MAX_BATCH_SIZE,
    MIN_BATCH_SIZE,
    ON_ERROR,
    THEMES,
    Settings,
    SettingsStore,
)

__all__ = ["SettingsPanel"]

#: What the theme combo shows for each stored value. The stored value is what the rest of
#: the application switches on, so the labels are a display concern and live here.
_THEME_LABELS = {
    "system": "Follow the system",
    "light": "Light",
    "dark": "Dark",
}

#: What the language combo shows, keyed by the stored value. Each name is written in the
#: language it selects -- the one place a user who cannot read the current interface can
#: still find their own -- so these are deliberately *not* run through ``tr``.
_LANGUAGE_LABELS = {"en": "English", "zh": "中文"}


class SettingsPanel(QWidget):
    """The preferences, editable in place.

    Args:
        store: where they are kept. Injected, so a test can point it at a temporary file
            and a real run points it at the user's state directory.
    """

    #: Emitted with the new :class:`Settings` after any change is written. A window that
    #: wants to re-theme itself listens here rather than polling the file.
    settings_changed = Signal(object)

    def __init__(self, store: SettingsStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._loading = False

        self._scroll, content = scrollable_content(self, "settings")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("SETTINGS"),
            title=tr("Make the workbench yours."),
            description=tr("Preferences are saved as you change them and take effect immediately."),
            accent=tr("yours"),
        )
        self._saved_note = QLabel("", self)
        self._saved_note.setObjectName("settings_saved_note")
        self._saved_note.setVisible(False)
        self._header.add_action(self._saved_note)
        layout.addWidget(self._header)

        current = store.read()

        self._appearance_card = SectionCard(self, title=tr("Appearance"))
        appearance_form = QFormLayout()
        self._theme = ComboBox(self._appearance_card)
        for value in THEMES:
            self._theme.addItem(tr(_THEME_LABELS[value]), value)
        self._theme.setCurrentIndex(self._theme.findData(current.theme))
        appearance_form.addRow(tr("Theme"), self._theme)
        self._appearance_card.add_layout(appearance_form)
        layout.addWidget(self._appearance_card)

        self._language_card = SectionCard(self, title=tr("Language"))
        language_form = QFormLayout()
        self._language = ComboBox(self._language_card)
        for value in LANGUAGES:
            self._language.addItem(_LANGUAGE_LABELS[value], value)
        self._language.setCurrentIndex(self._language.findData(current.language))
        language_form.addRow(tr("Language"), self._language)
        # Said where the choice is made, because this panel writes on every change and a
        # user who sees the rest of the interface stay in the old language is otherwise
        # looking at something that reads as broken. The panels render their strings when
        # they are built, so the new language arrives with the next launch.
        self._language_note = QLabel(tr("Takes effect after restart"), self._language_card)
        self._language_note.setWordWrap(True)
        language_form.addRow("", self._language_note)
        self._language_card.add_layout(language_form)
        layout.addWidget(self._language_card)

        self._defaults_card = SectionCard(self, title=tr("Defaults"))
        defaults_form = QFormLayout()
        self._batch_size = SpinBox(self._defaults_card)
        self._batch_size.setRange(MIN_BATCH_SIZE, MAX_BATCH_SIZE)
        self._batch_size.setValue(current.batch_size)
        self._batch_size.setToolTip(
            tr(
                "How many records the CLI holds before writing. Larger is faster and uses more "
                "memory; the tool warns above the point where that matters."
            )
        )
        defaults_form.addRow(tr("Default batch size"), self._batch_size)

        # Every combo below carries its value in the item's data and every read goes
        # through ``currentData``: these values are written into the settings file and
        # handed to the CLI, so they are data, while the labels are what translation may
        # rewrite. Reading them back through the label would go silently wrong the moment
        # one was translated -- the trap the execution panel's ``currentText`` reads were in.
        self._format = ComboBox(self._defaults_card)
        for value in FORMATS:
            self._format.addItem(tr(value), value)
        self._format.setCurrentIndex(self._format.findData(current.format))
        defaults_form.addRow(tr("Default output format"), self._format)

        self._on_error = ComboBox(self._defaults_card)
        for value in ON_ERROR:
            self._on_error.addItem(tr(value), value)
        self._on_error.setCurrentIndex(self._on_error.findData(current.on_error))
        defaults_form.addRow(tr("Default on error"), self._on_error)
        self._defaults_card.add_layout(defaults_form)

        self._where = QLabel(tr("Kept in {}").format(store.store), self._defaults_card)
        self._where.setWordWrap(True)
        self._where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._defaults_card.add_widget(self._where)
        layout.addWidget(self._defaults_card)
        layout.addStretch(1)

        self._batch_size.valueChanged.connect(self._save)
        self._format.currentIndexChanged.connect(self._save)
        self._on_error.currentIndexChanged.connect(self._save)
        self._theme.currentIndexChanged.connect(self._save)
        self._language.currentIndexChanged.connect(self._save)

    # -- reading -----------------------------------------------------------

    def current(self) -> Settings:
        """The settings as the controls currently describe them."""
        return self._store.read()

    def set_theme(self, value: str) -> None:
        """Choose a theme as if the user had picked it from the menu."""
        index = self._theme.findData(value)
        if index < 0:
            return
        if self._theme.currentIndex() == index:
            self._save()
        else:
            self._theme.setCurrentIndex(index)

    def set_language(self, value: str) -> None:
        """Choose a language as if the user had picked it from the menu."""
        index = self._language.findData(value)
        if index < 0:
            return
        if self._language.currentIndex() == index:
            self._save()
        else:
            self._language.setCurrentIndex(index)

    # -- writing -----------------------------------------------------------

    def _save(self) -> None:
        """Write every control's value and tell anyone listening.

        Every control is written rather than the one that changed, because the store does a
        read-modify-write of the whole file and a caller that only sent the change would
        leave the file's other fields at whatever they were before this panel was built.

        The re-entrancy guard is not decoration: writing a value back into a control emits
        its change signal, and without it the first edit would recurse until the stack ran
        out.
        """
        if self._loading:
            return
        self._loading = True
        try:
            updated = self._store.set(
                batch_size=self._batch_size.value(),
                format=self._format.currentData(),
                language=self._language.currentData(),
                on_error=self._on_error.currentData(),
                theme=self._theme.currentData(),
            )
        finally:
            self._loading = False
        self._saved_note.setText(tr("Saved"))
        self._saved_note.setVisible(True)
        self.settings_changed.emit(updated)

    # -- the panel contract ------------------------------------------------

    def shutdown(self) -> None:
        """Idempotent, like every other panel.

        There is no timer to stop and no child to kill here. It exists because a panel
        without a shutdown is the bug this project spent twenty-eight rounds on, and
        "this one does not need it" is how that bug was reasoned into existence.
        """
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True

    def store_path(self) -> pathlib.Path:
        """Where these preferences live. Exposed so a test can assert on the file."""
        return self._store.store
