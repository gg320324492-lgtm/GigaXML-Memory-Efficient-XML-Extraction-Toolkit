"""The document panel: choose a document, remember it, describe it.

**The one thing this panel must not do is pretend.** A drop handler that sets
``setAcceptDrops(True)`` and never looks at ``QMimeData`` will pass any test that checks
the attribute, and will do nothing at all when a user drags a file onto it. So the drop
path reads ``mimeData().urls()``, and it goes through exactly the same method the file
dialog and the recent-files list go through -- there is one way to open a document, and
three ways to reach it. That is also why the reverse control is worth having: dropping
``report.xml`` from a different directory has to open *that* file, not a same-named one
already in the list.

**Refusals are visible.** Dropping a directory, a ``.txt``, or a path that is not there
leaves the current document alone and says why. Qt signals refusal through
``event.isAccepted()`` being false, and the panel says it in words as well, because a
silent refusal is indistinguishable from a hang.

**The recent list is written to disk by the store, not by this widget.** See
:mod:`gigaxml.workbench.recent_files` for why the location is injected.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.icons import icon_pixmap
from gigaxml.gui.theme import tokens
from gigaxml.gui.widgets import (
    EmptyState,
    PageHeader,
    SectionCard,
    make_button,
    scrollable_content,
)
from gigaxml.workbench.document_info import DOCUMENT_SUFFIXES, describe, looks_like_document
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.recent_files import RecentFiles
from gigaxml.workbench.saved_configs import ConfigLibrary

#: Where the path is kept on a recent-files row. Stored rather than parsed back out of the
#: label, because the label carries a marker for a missing file and would then have to be
#: un-marked to recover the path.
_PATH_ROLE = Qt.ItemDataRole.UserRole


def first_local_file(mime: object) -> Path | None:
    """The first local file in a drop, or ``None`` if there is not one.

    Separate from the widget so the rule -- which URLs count, and what happens to a
    non-local one -- can be exercised without constructing an event. A ``file://`` URL is
    the only form a desktop drag produces; anything else (text, an HTTP URL) is not a
    document and is refused by returning ``None``.
    """
    urls = getattr(mime, "urls", None)
    if urls is None:
        return None
    for url in urls():
        if url.isLocalFile():
            return Path(url.toLocalFile())
    return None


class DocumentPanel(QWidget):
    """Pick a document, keep a list of recent ones, show what is known about it."""

    #: Emitted with the path of the document that is now open. The structure panel
    #: listens, so opening a document from anywhere updates everything that shows it.
    document_changed = Signal(str)

    #: Emitted when the header's global "Save config…" action is pressed.
    save_config_requested = Signal()

    #: Emitted with the path of a config the user picked from the recent-configs card.
    config_chosen = Signal(str)

    #: Emitted when the user asks to inspect the open document from its information card.
    structure_requested = Signal()

    def __init__(
        self,
        recent: RecentFiles,
        parent: QWidget | None = None,
        *,
        library: ConfigLibrary | None = None,
    ) -> None:
        super().__init__(parent)
        self._recent = recent
        self._library = library
        self._path: Path | None = None
        self._validation_state = "unchecked"
        self._validation_detail = ""
        self._hero_collapsed = False

        self.setAcceptDrops(True)
        self._build()
        self._show_info()
        self._refresh_recent()
        self._refresh_configs()

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        self._scroll, content = scrollable_content(self, "document")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("STEP 01 · OPEN DOCUMENT"),
            title=tr("Start with a large document."),
            description=tr(
                "Open an XML file or drop it here. GigaXML streams it in bounded memory."
            ),
            accent=tr("large document"),
        )
        self._save_config = make_button(
            tr("Save config…"), self, kind="secondary", icon_name="save"
        )
        self._save_config.clicked.connect(self.save_config_requested.emit)
        self._header.add_action(self._save_config)
        layout.addWidget(self._header)

        self._hero = QFrame(self)
        self._hero.setObjectName("hero_drop")
        hero_layout = QVBoxLayout(self._hero)
        hero_layout.setContentsMargins(28, 24, 28, 24)
        hero_layout.setSpacing(8)
        hero_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_icon = QLabel(self._hero)
        hero_icon.setPixmap(icon_pixmap("document", 28, tokens(False)["acc"]))
        hero_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(hero_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self._hero_icon = hero_icon
        hero_title = QLabel(tr("Drop an XML document here"), self._hero)
        hero_title.setObjectName("hero_title")
        hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(hero_title)
        self._hero_title = hero_title
        hero_description = QLabel(
            tr("or choose a file from disk — GigaXML streams it without loading it into memory."),
            self._hero,
        )
        hero_description.setObjectName("hero_description")
        hero_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_description.setWordWrap(True)
        hero_description.setFixedWidth(520)
        hero_layout.addWidget(hero_description, 0, Qt.AlignmentFlag.AlignHCenter)
        self._hero_description = hero_description
        self._compact_hint = QLabel(
            tr("Document loaded — drop another file or choose one."), self._hero
        )
        self._compact_hint.setObjectName("hero_compact_hint")
        self._compact_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._compact_hint.setVisible(False)
        hero_layout.addWidget(self._compact_hint, 0, Qt.AlignmentFlag.AlignHCenter)
        self._open = make_button(tr("Open document…"), self._hero, kind="primary", icon_name="open")
        self._open.clicked.connect(self.choose_document)
        hero_layout.addWidget(self._open, 0, Qt.AlignmentFlag.AlignHCenter)
        self._drag_hint = QLabel(tr("or drag an .xml or .xml.gz file onto this window"), self._hero)
        self._drag_hint.setObjectName("drag_hint")
        self._drag_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(self._drag_hint)
        # The drop zone sits in a scrolling column that is shorter than the page's full
        # height. A preferred-height frame is allowed to shrink there, which squeezed the
        # wrapped description into the button and cut the button's own text in half. Pin
        # the frame to the height its contents ask for; the page scrolls instead.
        self._hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hero.setMinimumHeight(232)
        self._open.setMinimumHeight(36)
        self._open.setMinimumWidth(125)
        layout.addWidget(self._hero)

        self._info_card = SectionCard(self, title=tr("Current document"))
        self._analyse = make_button(
            tr("Analyse structure"), self._info_card, kind="secondary", icon_name="search"
        )
        self._analyse.clicked.connect(self.structure_requested.emit)
        self._analyse.setVisible(False)
        self._info_card.add_header_action(self._analyse)
        # Filled by `_show_info`, which owns the wording for both the empty and the
        # populated case -- two places to write "no document open" is one place too many.
        self._info = QLabel("", self._info_card)
        self._info.setWordWrap(True)
        self._info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._info.setObjectName("document_info")
        self._info_card.add_widget(self._info)
        self._validation_note = QLabel("", self._info_card)
        self._validation_note.setObjectName("document_validation")
        self._validation_note.setWordWrap(True)
        self._validation_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._validation_note.setVisible(False)
        self._info_card.add_widget(self._validation_note)
        layout.addWidget(self._info_card)

        recent_row = QHBoxLayout()
        recent_row.setSpacing(20)

        self._recent_card = SectionCard(self, title=tr("Recent documents"))
        self._list = QListWidget(self._recent_card)
        self._list.setObjectName("recent_list")
        self._list.itemActivated.connect(self._open_recent_item)
        self._recent_card.add_widget(self._list, 1)
        self._recent_empty = EmptyState(
            self._recent_card,
            icon="document",
            title=tr("No recent documents yet"),
            description=tr("Open a document and it will be listed here for next time."),
            action_text=tr("Open document…"),
        )
        self._recent_empty.action_clicked.connect(self.choose_document)
        self._recent_card.add_widget(self._recent_empty, 1)

        buttons = QHBoxLayout()
        self._forget = make_button(
            tr("Remove from list"), self._recent_card, kind="ghost", icon_name="delete"
        )
        self._forget.clicked.connect(self._remove_selected)
        self._clear = make_button(
            tr("Clear list"), self._recent_card, kind="ghost", icon_name="delete"
        )
        self._clear.clicked.connect(self._clear_recent)
        buttons.addStretch(1)
        buttons.addWidget(self._forget)
        buttons.addWidget(self._clear)
        self._recent_card.add_layout(buttons)

        self._recent_note = QLabel("", self._recent_card)
        self._recent_note.setWordWrap(True)
        self._recent_card.add_widget(self._recent_note)
        recent_row.addWidget(self._recent_card, 1)

        self._configs_card = SectionCard(self, title=tr("Recent configs"))
        self._config_list = QListWidget(self._configs_card)
        self._config_list.setObjectName("recent_config_list")
        self._config_list.itemActivated.connect(self._open_config_item)
        self._configs_card.add_widget(self._config_list, 1)
        self._config_empty = EmptyState(
            self._configs_card,
            icon="fields",
            title=tr("No saved configs yet"),
            description=tr("Save a config from the Fields tab and it will appear here."),
        )
        self._configs_card.add_widget(self._config_empty, 1)
        self._config_note = QLabel("", self._configs_card)
        self._config_note.setWordWrap(True)
        self._configs_card.add_widget(self._config_note)
        recent_row.addWidget(self._configs_card, 1)
        layout.addLayout(recent_row, 1)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self._pin_hero_size()

    def _pin_hero_size(self) -> None:
        """Re-pin the drop zone once the application style sheet has set its metrics.

        Before the style sheet is applied the wrapped labels and the button report a
        smaller size hint (198 px / 26 px on Windows), so pinning the pre-style hint still
        let the scrolling column squeeze the description under the button and clip the
        button's text. The styled hint is the one that has to hold.

        The wrapped description is measured at its fixed width rather than from
        ``sizeHint()``: Qt reports a narrow wrapped width there, which made a longer
        translation wrap onto a third line the layout then clipped. Summing the laid-out
        heights keeps the drop zone tall enough for any language.
        """
        if self._path is not None:
            self._apply_hero_state()
            return
        layout = self._hero.layout()
        margins = layout.contentsMargins()
        description_height = self._hero_description.heightForWidth(self._hero_description.width())
        self._hero_description.setMinimumHeight(description_height)
        heights = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None:
                continue
            if widget is self._hero_description:
                heights.append(description_height)
            else:
                heights.append(widget.sizeHint().height())
        spacing = layout.spacing() * max(0, len(heights) - 1)
        needed = margins.top() + margins.bottom() + sum(heights) + spacing
        self._hero.setMinimumHeight(max(232, needed))
        self._open.setMinimumHeight(max(36, self._open.sizeHint().height()))
        self._open.setMinimumWidth(max(125, self._open.sizeHint().width() + 8))

    def _apply_hero_state(self) -> None:
        """Collapse the drop zone to a compact bar once a document is loaded."""
        collapsed = self._path is not None
        if collapsed == self._hero_collapsed:
            return
        self._hero_collapsed = collapsed
        layout = self._hero.layout()
        if layout is not None:
            layout.setContentsMargins(16, 8, 16, 8) if collapsed else layout.setContentsMargins(
                28, 24, 28, 24
            )
            layout.setSpacing(4 if collapsed else 8)
        for widget in (
            self._hero_icon,
            self._hero_title,
            self._hero_description,
            self._drag_hint,
        ):
            widget.setVisible(not collapsed)
        self._compact_hint.setVisible(collapsed)
        if collapsed:
            self._hero.setMinimumHeight(72)
            self._hero.setMaximumHeight(88)
        else:
            self._hero.setMaximumHeight(16777215)
            self._pin_hero_size()

    def validation_state(self) -> str:
        return self._validation_state

    def validation_badge_text(self) -> str:
        return self._info_card.badge_text()

    def validation_note_text(self) -> str:
        return self._validation_note.text()

    def note_parse_failure(self, message: str) -> None:
        if self._path is None:
            return
        self._validation_state = "invalid"
        self._validation_detail = message
        self._show_info()

    def note_parse_valid(self) -> None:
        if self._path is None:
            return
        self._validation_state = "valid"
        self._validation_detail = ""
        self._show_info()

    # -- opening -----------------------------------------------------------

    def choose_document(self) -> None:
        """The file dialog. Offers exactly the suffixes a drop is allowed to be."""
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            tr("Open a document"),
            "",
            tr("XML documents (*.xml *.xml.gz);;All files (*)"),
        )
        if chosen:
            self.open_document(Path(chosen))

    def open_document(self, path: Path | str) -> bool:
        """Open ``path`` if it is a document. Returns whether it was opened.

        The single entry point for all three routes. A refusal changes nothing and says
        why; the current document stays open, because a failed drop that also closed what
        the user was looking at would be worse than doing nothing.
        """
        target = Path(path)
        if not looks_like_document(target):
            suffixes = f" {tr('or')} ".join(DOCUMENT_SUFFIXES)
            self._info.setText(
                tr("not a document: {} (expected an existing {} file)").format(target, suffixes)
            )
            return False

        self._path = target
        self._validation_state = "unchecked"
        self._validation_detail = ""
        self._recent.add(target)
        self._refresh_recent()
        self._show_info()
        self._apply_hero_state()
        self.document_changed.emit(str(target))
        return True

    def current_document(self) -> Path | None:
        """The open document, or ``None``. What a drop is judged by."""
        return self._path

    def restore_document(self, path: Path | str | None) -> None:
        """Show ``path`` as the open document without emitting or re-recording it.

        Used by a window rebuilt in another language: the old window already recorded
        the file as recent and announced it, so the replacement only has to show it.
        """
        self._path = Path(path) if path is not None else None
        self._validation_state = "unchecked"
        self._validation_detail = ""
        self._show_info()
        self._apply_hero_state()

    def recent_paths(self) -> tuple[Path, ...]:
        """What the list is showing, in order. For the panel's own callers."""
        return self._recent.paths()

    def store_path(self) -> Path:
        """The file the list is kept in. Exposed so a caller can tell the user where."""
        return self._recent.store

    def forget(self, path: Path | str) -> None:
        """Drop one entry. The only operation that removes something the user added."""
        self._recent.remove(path)
        self._refresh_recent()

    def clear_recent(self) -> None:
        """Drop every entry."""
        self._recent.clear()
        self._refresh_recent()

    def refresh(self) -> None:
        """Re-read the store. What makes a document that vanished show as missing."""
        self._refresh_recent()

    def refresh_configs(self) -> None:
        """Re-read the recent-config list after a config was saved or opened."""
        self._refresh_configs()

    # -- what the widgets are showing, for callers that need to check ---------

    def information_text(self) -> str:
        return self._info.text()

    def recent_list_text(self) -> str:
        return "\n".join(
            self._list.item(row).text()  # type: ignore[union-attr]
            for row in range(self._list.count())
        )

    def recent_note_text(self) -> str:
        return self._recent_note.text()

    def config_list_text(self) -> str:
        return "\n".join(
            self._config_list.item(row).text()  # type: ignore[union-attr]
            for row in range(self._config_list.count())
        )

    def config_note_text(self) -> str:
        return self._config_note.text()

    # -- the recent list ---------------------------------------------------

    def _refresh_recent(self) -> None:
        """Rebuild the list from the store, marking entries whose file is gone."""
        self._list.clear()
        missing = 0
        for entry in self._recent.entries():
            item = QListWidgetItem(
                entry.name if entry.exists else tr("{}  (missing)").format(entry.name)
            )
            item.setData(_PATH_ROLE, str(entry.path))
            item.setToolTip(str(entry.path))
            if not entry.exists:
                missing += 1
                item.setForeground(Qt.GlobalColor.gray)
            self._list.addItem(item)
        has_entries = self._list.count() > 0
        self._list.setVisible(has_entries)
        self._recent_empty.setVisible(not has_entries)
        if missing:
            # Said in words as well as in grey, because colour alone is not a message and
            # a user whose drive is unplugged deserves to be told what happened.
            self._recent_note.setText(
                tr(
                    "{} of these files are not there at the moment. They are kept so you "
                    "can see what you had; opening one will say so rather than fail silently."
                ).format(missing)
            )
        else:
            self._recent_note.setText("")

    def _refresh_configs(self) -> None:
        """Rebuild the recent-config list from the library, if one was injected."""
        self._config_list.clear()
        missing = 0
        seen: set[str] = set()
        library = self._library
        if library is not None:
            for entry in library.recent_entries():
                key = str(entry.path)
                seen.add(key)
                label = (
                    entry.path.name if entry.exists else tr("{}  (missing)").format(entry.path.name)
                )
                item = QListWidgetItem(label)
                item.setData(_PATH_ROLE, key)
                item.setToolTip(key)
                if not entry.exists:
                    missing += 1
                    item.setForeground(Qt.GlobalColor.gray)
                self._config_list.addItem(item)
            for name in library.names():
                path = library.load(name).path
                key = str(path)
                if key in seen:
                    continue
                item = QListWidgetItem(name)
                item.setData(_PATH_ROLE, key)
                item.setToolTip(key)
                self._config_list.addItem(item)
        has_entries = self._config_list.count() > 0
        self._config_list.setVisible(has_entries)
        self._config_empty.setVisible(not has_entries)
        if missing:
            self._config_note.setText(
                tr(
                    "{} of these files are not there at the moment. They are kept so you "
                    "can see what you had; opening one will say so rather than fail silently."
                ).format(missing)
            )
        else:
            self._config_note.setText("")

    def _open_config_item(self, item: QListWidgetItem) -> None:
        stored = item.data(_PATH_ROLE)
        if isinstance(stored, str):
            self.config_chosen.emit(stored)

    def _selected_path(self) -> Path | None:
        item = self._list.currentItem()
        if item is None:
            return None
        stored = item.data(_PATH_ROLE)
        return Path(stored) if isinstance(stored, str) else None

    def _open_recent_item(self, item: QListWidgetItem) -> None:
        stored = item.data(_PATH_ROLE)
        if isinstance(stored, str):
            self.open_document(Path(stored))

    def _remove_selected(self) -> None:
        path = self._selected_path()
        if path is not None:
            self.forget(path)

    def _clear_recent(self) -> None:
        self.clear_recent()

    # -- the information bar ----------------------------------------------

    def _show_info(self) -> None:
        if self._path is None:
            self._info.setText(tr("no document open"))
            self._info_card.set_badge("")
            self._validation_note.setText("")
            self._validation_note.setVisible(False)
            self._analyse.setVisible(False)
            return
        info = describe(self._path)
        when = info.modified.strftime("%Y-%m-%d %H:%M:%S") if info.modified else tr("unknown")
        parts = [
            str(info.path),
            f"{info.size_mib:.2f} MiB ({info.size_bytes:,} bytes)",
            tr("modified {}").format(when),
        ]
        note = info.estimate_note()
        if note:
            parts.append(note)
        self._info.setText("\n".join(parts))
        badge = {
            "valid": tr("Parse check passed"),
            "invalid": tr("Parse check failed"),
            "unchecked": tr("Not checked yet"),
        }.get(self._validation_state, tr("Not checked yet"))
        self._info_card.set_badge(badge)
        badge_widget = self._info_card._badge
        badge_widget.setProperty(
            "state",
            {"invalid": "error", "unchecked": "warning"}.get(self._validation_state, ""),
        )
        badge_widget.style().unpolish(badge_widget)
        badge_widget.style().polish(badge_widget)
        validation_text = self._validation_detail
        if not validation_text and self._validation_state == "unchecked":
            validation_text = tr("Metadata read — run Analyse to verify well-formedness.")
        self._validation_note.setText(validation_text)
        self._validation_note.setVisible(bool(validation_text))
        self._validation_note.setProperty(
            "state", "error" if self._validation_state == "invalid" else ""
        )
        self._validation_note.style().unpolish(self._validation_note)
        self._validation_note.style().polish(self._validation_note)
        self._analyse.setVisible(True)

    # -- dropping ----------------------------------------------------------

    def _set_dragging(self, active: bool) -> None:
        self._hero.setProperty("dragging", active)
        self._hero.style().unpolish(self._hero)
        self._hero.style().polish(self._hero)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt naming)
        """Accept the drag only if it carries something this panel would open.

        Saying yes here and no on the drop would make the cursor promise something the
        panel does not intend to do.
        """
        candidate = first_local_file(event.mimeData())
        if candidate is not None and looks_like_document(candidate):
            self._set_dragging(True)
            event.acceptProposedAction()
            return
        self._set_dragging(False)
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 (Qt naming)
        """Keep the drag alive over the panel once it has been accepted."""
        candidate = first_local_file(event.mimeData())
        if candidate is not None and looks_like_document(candidate):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 (Qt naming)
        self._set_dragging(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 (Qt naming)
        """Open the dropped file, and accept only if that worked.

        ``isAccepted()`` is the machine-readable half of this: a caller that never looks
        at the information bar still finds out whether the drop was taken. A refusal here
        is deliberate and is also said in words.
        """
        self._set_dragging(False)
        candidate = first_local_file(event.mimeData())
        if candidate is None:
            self._info.setText(tr("that drop carried no file"))
            event.ignore()
            return
        if not self.open_document(candidate):
            event.ignore()
            return
        event.acceptProposedAction()
