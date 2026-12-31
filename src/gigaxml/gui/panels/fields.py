"""The field configuration panel: a table of fields, and the project's verdict on it.

**There is no validation in this file, and that is deliberate.** The brief makes a second
implementation of the path, type and name rules a rejection, and the surest way to comply
is to have nothing to comply with: every keystroke builds a config mapping and hands it to
:func:`gigaxml.config.parse_config`, and whatever that function says is what the user is
shown. The type dropdown is filled from :class:`gigaxml.fields.FieldType`, so a type the
library does not know cannot be offered.

**Where the rules live.** ``gigaxml.gui.field_rows`` assembles and submits; this file only
moves data between widgets and that module. Anything that looks like a rule appearing here
-- a regular expression over a path, a set of type names, a check for repeated field names
-- would be the thing the brief forbids.

**Editing is live.** Every change re-validates, because a panel that only complains when
you press a button teaches the user to press the button. The message shown is the library's
own sentence, unedited, including its own name for the table.
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, replace
from pathlib import Path

import yaml
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QCompleter,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from gigaxml.errors import InspectionError
from gigaxml.gui.field_rows import (
    FIELD_TYPE_NAMES,
    FieldRow,
    ValidationResult,
    build_config_dict,
    rows_from_config,
    validate,
)
from gigaxml.gui.inspect_report import Candidate
from gigaxml.gui.widgets import (
    ComboBox,
    PageHeader,
    SectionCard,
    make_button,
    scrollable_content,
)
from gigaxml.inspection.candidate_config import (
    container_fields,
    infer_type_from_values,
    render_config,
)
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.i18n import current_language, tr
from gigaxml.workbench.sampling import (
    discard_run_directory,
    make_run_directory,
    read_table,
    sample_args,
)
from gigaxml.workbench.saved_configs import ConfigLibrary, SavedConfig

#: How often the UI thread drains what the reader thread collected. Matches the other
#: panels; the reasoning is in :mod:`gigaxml.gui.panels.execution`.
PUMP_INTERVAL_MS = 50

#: How many records the bounded sample reads when inferring field types. Bounded so
#: "From candidate" never turns into a full-document scan.
TYPE_SAMPLE_ROWS = 200


@dataclass(frozen=True)
class _SingleCandidateReport:
    """The minimal report shape used when a candidate is set without a shared report."""

    source: str
    candidates: tuple[Candidate, ...]
    shadowed_prefixes: tuple[str, ...] = ()
    values_truncated: bool = False


def _set_error_state(widget: QWidget, error: bool) -> None:
    widget.setProperty("state", "error" if error else "")
    widget.style().unpolish(widget)
    widget.style().polish(widget)


#: The columns, in order.
HEADERS = ["field name", "path", "type", "required"]

#: Where the row a drag started from is remembered. Not read from the view during a drop,
#: because the view's current row can change while the drag is in flight.
_COLUMN_NAME = 0
_COLUMN_PATH = 1
_COLUMN_TYPE = 2
_COLUMN_REQUIRED = 3


class FieldConfigPanel(QWidget):
    """Edit the fields a config will extract."""

    #: Emitted whenever the table changes, so the preview knows to re-sample.
    config_changed = Signal()

    #: Emitted after a validated config was written to disk.
    config_saved = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        library: ConfigLibrary | None = None,
    ) -> None:
        """Build the table.

        Args:
            library: where saved configurations are remembered. Injected and optional, so
                a test may pass a temporary directory -- or nothing, and get a panel that
                still saves to a path but remembers nothing about it.
        """
        super().__init__(parent)
        self._library = library
        self._rows: list[FieldRow] = []
        self._namespaces: dict[str, str] = {}
        self._on_error: str | None = None
        self._result: ValidationResult | None = None
        self._path_choices: tuple[str, ...] = ()
        self._candidate: Candidate | None = None
        self._candidate_index: int | None = None
        self._source: Path | None = None
        #: The shared analysis report, set by the window when the structure panel finishes.
        self._report: object | None = None
        #: The type-inference sample: a child process, its own directory, its own timer.
        self._regenerate_process: CliProcess | None = None
        self._regenerate_directory: Path | None = None
        self._generated_config: Path | None = None
        self._saved_config: Path | None = None
        self._sample_output: Path | None = None
        self._type_sample_note = ""
        self._type_sample_key: str | None = None
        self._type_sample_arg: int | None = None
        self._container_names: tuple[str, ...] = ()
        self._container_note = ""
        self._generate_result: RunResult | None = None
        self._generate_done = False
        #: Which request the child in flight belongs to, so an abandoned one cannot report
        #: into a table that has moved on.
        self._regenerate_generation = 0
        self._generate_generation = 0
        self._suspend = False

        self._build()

        self._regenerate_pump = QTimer(self)
        self._regenerate_pump.setInterval(PUMP_INTERVAL_MS)
        self._regenerate_pump.timeout.connect(self._drain_regenerate)
        self._refresh_regenerate()
        self.add_row()

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        self._scroll, content = scrollable_content(self, "fields")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("STEP 03 · FIELDS"),
            title=tr("Choose what to extract."),
            description=tr(
                "Pick a candidate, adjust the fields, and save a config the CLI accepts."
            ),
            accent=tr("what to extract"),
        )
        self._regenerate = make_button(
            tr("From candidate"), self, kind="primary", icon_name="structure"
        )
        self._regenerate.setToolTip(
            tr(
                "Fill the record path and the field list from the candidate selected in the "
                "structure panel: its direct children and its attributes."
            )
        )
        self._regenerate.clicked.connect(self.regenerate_from_candidate)
        self._export = make_button(tr("Save config…"), self, kind="secondary", icon_name="save")
        self._export.clicked.connect(self.choose_save_path)
        self._header.add_action(self._regenerate)
        self._header.add_action(self._export)
        layout.addWidget(self._header)

        self._record_card = SectionCard(self, title=tr("Record"))
        record_layout = QHBoxLayout()
        record_layout.addWidget(QLabel(tr("record path"), self._record_card))
        self._record = QLineEdit(self._record_card)
        self._record.setPlaceholderText("/catalog/products/product")
        self._record.textChanged.connect(self._on_edited)
        record_layout.addWidget(self._record, 1)
        self._infer_types = QCheckBox(tr("Infer types from the document"), self._record_card)
        self._infer_types.setChecked(True)
        self._infer_types.setToolTip(
            tr(
                "Look at the values in the document and type each field as narrowly as it "
                "can be — a column of numbers becomes a number rather than text. Untick it "
                "and every field arrives as text, which is lossless and never wrong but "
                "leaves the types for you to set."
            )
        )
        record_layout.addWidget(self._infer_types)
        self._record_card.add_layout(record_layout)
        layout.addWidget(self._record_card)

        self._table_card = SectionCard(self, title=tr("Fields"))
        self._table = QTableWidget(0, len(HEADERS), self._table_card)
        self._table.setObjectName("field_table")
        self._table.setHorizontalHeaderLabels([tr(header) for header in HEADERS])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # Rows are dragged to reorder them. The move itself is done on the data and the
        # table rebuilt, because the cells hold widgets and Qt's own internal move carries
        # the items but leaves the widgets behind.
        self._table.setDragEnabled(True)
        self._table.setAcceptDrops(True)
        self._table.setDropIndicatorShown(True)
        self._table.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(40)
        # The four columns share the card rather than sitting in its left fifth: the name
        # and path editors stretch, while the type and required boxes keep a fixed width.
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(_COLUMN_NAME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COLUMN_PATH, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COLUMN_TYPE, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(_COLUMN_TYPE, 130)
        header.setSectionResizeMode(_COLUMN_REQUIRED, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(_COLUMN_REQUIRED, 90)
        self._table.itemSelectionChanged.connect(self._on_edited)
        self._table_card.add_widget(self._table, 1)

        buttons = QHBoxLayout()
        for label, slot, icon_name in (
            ("Add", self.add_row, "add"),
            ("Delete", self.delete_selected, "delete"),
            ("Move up", lambda: self.move_selected(-1), "up"),
            ("Move down", lambda: self.move_selected(1), "down"),
        ):
            button = make_button(tr(label), self._table_card, kind="ghost", icon_name=icon_name)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        self._table_card.add_layout(buttons)

        self._message = QLabel("", self._table_card)
        self._message.setObjectName("field_message")
        self._message.setWordWrap(True)
        self._message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._table_card.add_widget(self._message)
        self._row_hint = QLabel("", self._table_card)
        self._row_hint.setObjectName("field_row_hint")
        self._row_hint.setWordWrap(True)
        self._row_hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._row_hint.setVisible(False)
        self._table_card.add_widget(self._row_hint)
        layout.addWidget(self._table_card, 1)

    # -- the data ----------------------------------------------------------

    def rows(self) -> tuple[FieldRow, ...]:
        """The table as data. The single source of truth; the widgets are a rendering."""
        return tuple(self._rows)

    def set_rows(self, rows: list[FieldRow] | tuple[FieldRow, ...]) -> None:
        self._rows = list(rows)
        self._render()
        self._on_edited()

    def record_path(self) -> str:
        return self._record.text().strip()

    def set_record_path(self, path: str) -> None:
        self._record.setText(path)

    def type_of(self, name: str) -> str | None:
        """The type one field currently carries, or ``None`` if there is no such row."""
        return next((row.type_name for row in self._rows if row.name == name), None)

    def set_infer_types(self, infer: bool) -> None:
        """Tick or untick type inference, as if the user had.

        **Only affects the next "From candidate"**, not the fields already on screen: a
        checkbox that silently retyped the table would leave the user looking at rows they
        never asked for. Regenerating is the deliberate act that applies it.
        """
        self._infer_types.setChecked(infer)

    def is_inferring_types(self) -> bool:
        return self._infer_types.isChecked()

    def set_field_type(self, name: str, type_name: str) -> bool:
        """Retype one field, as if the user had chosen it from that row's dropdown.

        Goes through the data rather than the widget, which is the panel's own rule --
        :meth:`rows` is the truth and the table is a rendering of it -- so there is one way
        to change a field and no way to change one that skips the rebuild.

        **The override is kept.** A field the analysis typed for the user can be typed
        differently afterwards, and the change survives the next thing that happens to the
        panel. Inference that cannot be overridden is not a default; it is a decision made
        on the user's behalf.

        Returns whether a row of that name was there to retype, so a caller can tell a
        silent no-op from a change it made.
        """
        if type_name not in FIELD_TYPE_NAMES:
            return False
        rows = [
            row if row.name != name else replace(row, type_name=type_name) for row in self._rows
        ]
        if rows == self._rows:
            return False
        self.set_rows(rows)
        return True

    def set_namespaces(self, namespaces: dict[str, str]) -> None:
        """The namespace map field paths are resolved against.

        Taken from the analysed document rather than typed here: the map is a property of
        the document, and asking the user to retype it would be asking them to keep two
        things in step by hand.
        """
        self._namespaces = dict(namespaces)
        self._on_edited()

    def set_on_error(self, policy: str | None) -> None:
        self._on_error = policy
        self._on_edited()

    def set_path_choices(self, paths: tuple[str, ...]) -> None:
        """What the path boxes complete against -- the path table from the analysis."""
        self._path_choices = paths
        self._install_completers()

    def path_choices(self) -> tuple[str, ...]:
        return self._path_choices

    # -- editing -----------------------------------------------------------

    def add_row(self) -> None:
        self.set_rows([*self._rows, FieldRow(name="", path="")])
        self._table.setCurrentCell(len(self._rows) - 1, _COLUMN_NAME)

    def delete_selected(self) -> None:
        index = self._table.currentRow()
        if index >= 0:
            self.delete_row(index)

    def delete_row(self, index: int) -> None:
        if 0 <= index < len(self._rows):
            remaining = [row for position, row in enumerate(self._rows) if position != index]
            self.set_rows(remaining)

    def move_selected(self, offset: int) -> None:
        index = self._table.currentRow()
        if index >= 0:
            self.move_row(index, index + offset)

    def move_row(self, source: int, target: int) -> None:
        """Move a row, as a drag would. Out-of-range targets clamp to the ends."""
        if not 0 <= source < len(self._rows):
            return
        target = max(0, min(target, len(self._rows) - 1))
        if target == source:
            return
        rows = list(self._rows)
        row = rows.pop(source)
        rows.insert(target, row)
        self.set_rows(rows)
        self._table.setCurrentCell(target, _COLUMN_NAME)

    def regenerate_from_candidate(self) -> None:
        """Fill the table from the candidate, using the shared report and a bounded sample.

        The config comes from the parser-free renderer -- the same bytes
        ``inspect --generate-config`` writes -- so no ``inspect`` child is started. When
        type inference is ticked, one bounded ``sample`` child reads at most
        :data:`TYPE_SAMPLE_ROWS` records and the types are inferred from that sample; the
        message says how many records were sampled.
        """
        source = self._source
        index = self._candidate_index
        if source is None or index is None or self._candidate is None:
            self._message.setText(tr("select a candidate in the structure panel first"))
            return
        # Clicking again means "the one selected now", so the request in flight is
        # abandoned rather than allowed to finish and win: leaving it would fill the table
        # with the fields of a candidate the user has moved off. Same shape as the
        # structure panel's example values, and the same two parts -- the generation check
        # decides which answer is correct, the cancellation decides that the other one
        # stops running.
        self._cancel_regenerate()
        self._regenerate_generation += 1
        generation = self._regenerate_generation
        discard_run_directory(self._regenerate_directory)
        self._regenerate_directory = make_run_directory("gigaxml-generate-")
        self._generated_config = self._regenerate_directory / "config.yaml"
        self._sample_output = self._regenerate_directory / "sample.csv"
        self._type_sample_note = ""
        report, candidate_index = self._report_for_candidate(source, index)
        try:
            text = render_config(report, candidate_index=candidate_index)
        except InspectionError as exc:
            self._message.setText(str(exc))
            return
        self._generated_config.write_text(text, encoding="utf-8")
        payload = yaml.safe_load(text)
        record, rows = rows_from_config(payload if isinstance(payload, dict) else {})
        if record:
            self._record.setText(record)
        containers = container_fields(
            report,
            record or getattr(self._candidate, "path", ""),
            {row.name: {"path": row.path} for row in rows if row.name},
        )
        self._set_container_fields(containers)
        self.set_rows(list(rows))
        if not self._infer_types.isChecked():
            return
        self._message.setText(tr("inferring types from a sample…"))
        process = CliProcess(
            sample_args(source, self._generated_config, TYPE_SAMPLE_ROWS, self._sample_output),
            on_finished=lambda run, gen=generation: self._note_generated_config(run, gen),
        )
        self._regenerate_process = process
        process.start()
        self._regenerate_pump.start()

    def _report_for_candidate(self, source: Path, index: int) -> tuple[object, int]:
        """The report to render from, and the 1-based candidate index inside it."""
        if self._report is not None:
            return self._report, index + 1
        candidate = self._candidate
        assert candidate is not None
        return _SingleCandidateReport(source=str(source), candidates=(candidate,)), 1

    def shutdown(self) -> None:
        """Give up what the window cannot clean up when it closes.

        **This panel had no shutdown at all.** The window called execution, preview and
        structure on close and never called this one, so the regenerate pump kept firing at
        a window nobody was looking at and its child kept reading pipes. That is the shape
        the CI segfault's stack shows: a timer firing into something that is already gone.

        Idempotent for the same reason the other three are: the window closes this panel and
        a test may also close the panel itself, and both routes land here.
        """
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        self._cancel_regenerate()

    def _cancel_regenerate(self) -> None:
        """Stop the sample in flight, if there is one, and forget it."""
        process = self._regenerate_process
        self._regenerate_process = None
        if process is not None:
            process.kill()
        # After kill(), not before. kill waits for the callback, and the callback is what
        # sets this flag -- so clearing it first would be undone by the very step it is
        # meant to forget, and the line would read as "forget it" while doing nothing.
        self._generate_done = False
        self._regenerate_pump.stop()

    def _note_generated_config(self, run: RunResult, generation: int) -> None:
        """Reader thread. Records the sample outcome and touches no widget.

        No filtering by generation here. It used to filter -- a superseded request's answer
        was dropped before it could reach the slot -- because ``CliProcess.kill`` returned
        without joining its reader thread when the child had already exited, so a request
        that finished on its own could report *after* the one that replaced it. That is
        fixed where it belongs, in ``kill``: it now always waits for the callback, so by the
        time the next request starts, the previous one has already reported. Two mechanisms
        for one rule would only leave the next person guessing which one to trust.
        """
        self._generate_result = run
        self._generate_generation = generation
        self._generate_done = True

    def _drain_regenerate(self) -> None:
        """UI thread. Reads the bounded sample and infers the table's types from it."""
        if not self._generate_done:
            return
        self._generate_done = False
        if self._generate_generation != self._regenerate_generation:
            # Belt and braces, and a different job from the filter above: this catches the
            # case where the answer was recorded correctly and the user clicked again
            # before the UI thread got a turn, so the answer no longer matches the row.
            return
        run = self._generate_result
        self._regenerate_process = None
        self._regenerate_pump.stop()
        if run is None or not run.ok:
            warnings = run.warnings if run is not None else []
            first = next((line for line in warnings if line.strip()), None)
            if first:
                self._set_type_sample_note("", literal=first)
            else:
                self._set_type_sample_note(
                    "the sample for type inference failed; every type is string"
                )
            self.validate_now()
            return
        sample_output = self._sample_output
        if sample_output is None or not sample_output.is_file():
            self._set_type_sample_note(
                "the sample for type inference wrote no rows; every type is string"
            )
            self.validate_now()
            return
        headers, sample_rows = read_table(sample_output)
        by_column: dict[str, list[str]] = {}
        for column, header in enumerate(headers):
            by_column[header] = [row[column] for row in sample_rows if column < len(row)]
        updated = [
            replace(row, type_name=infer_type_from_values(by_column[row.name])[0])
            if row.name in by_column
            else row
            for row in self._rows
        ]
        if sample_rows:
            self._set_type_sample_note("types inferred from {} sampled records", len(sample_rows))
        else:
            self._set_type_sample_note("no records were sampled; every type is string")
        self.set_rows(updated)

    def is_regenerating(self) -> bool:
        """Whether a type-inference sample is in flight."""
        return self._regenerate_process is not None

    def generated_config_path(self) -> Path | None:
        """Where the generated config is, for a caller that wants to look at it."""
        return self._generated_config

    def set_report(self, report: object | None) -> None:
        """The shared analysis report the candidate came from."""
        self._report = report

    def snapshot_state(self) -> dict[str, object]:
        """Everything a rebuilt window needs to put this panel back as it was."""
        return {
            "source": self._source,
            "rows": self.rows(),
            "record_path": self.record_path(),
            "candidate": self._candidate,
            "candidate_index": self._candidate_index,
            "infer_types": self.is_inferring_types(),
            "namespaces": dict(self._namespaces),
            "path_choices": self._path_choices,
            "generated_config": self._generated_config,
            "type_sample_key": self._type_sample_key,
            "type_sample_arg": self._type_sample_arg,
            "type_sample_literal": self._type_sample_note if self._type_sample_key is None else "",
            "container_names": self._container_names,
        }

    def restore_state(self, state: dict[str, object]) -> None:
        """Put back a state taken by :meth:`snapshot_state` (language switch)."""
        source = state.get("source")
        if isinstance(source, Path):
            self.set_source(source)
        namespaces = state.get("namespaces")
        if isinstance(namespaces, dict):
            self._namespaces = {str(key): str(value) for key, value in namespaces.items()}
        choices = state.get("path_choices")
        if isinstance(choices, tuple):
            self._path_choices = choices
            self._install_completers()
        candidate = state.get("candidate")
        index = state.get("candidate_index")
        self.set_candidate(
            candidate,  # type: ignore[arg-type]
            index if isinstance(index, int) else None,
        )
        infer = state.get("infer_types")
        if isinstance(infer, bool):
            self.set_infer_types(infer)
        generated = state.get("generated_config")
        if isinstance(generated, Path) and generated.is_file():
            self._generated_config = generated
        container_names = state.get("container_names")
        if isinstance(container_names, (list, tuple)):
            self._set_container_fields(tuple(str(name) for name in container_names))
        key = state.get("type_sample_key")
        if isinstance(key, str):
            arg = state.get("type_sample_arg")
            self._set_type_sample_note(
                key, arg if isinstance(arg, int) and not isinstance(arg, bool) else None
            )
        else:
            literal = state.get("type_sample_literal")
            self._set_type_sample_note("", literal=literal if isinstance(literal, str) else "")
        record_path = state.get("record_path")
        if isinstance(record_path, str):
            self._record.setText(record_path)
        rows = state.get("rows")
        if isinstance(rows, (list, tuple)):
            self.set_rows(rows)

    def clear_generated_config(self) -> None:
        """Forget the previous document's generated config path."""
        self._generated_config = None
        self._set_type_sample_note("", literal="")
        self._set_container_fields(())

    def _set_type_sample_note(
        self, key: str, arg: int | None = None, *, literal: str | None = None
    ) -> None:
        """Store the sample note as a key so a language switch re-renders it.

        The snapshot taken before rebuilding the window must not carry translated text:
        restoring a Chinese note into an English window is how the status line ended up
        mixing both languages.
        """
        if literal is not None:
            self._type_sample_key = None
            self._type_sample_arg = None
            self._type_sample_note = literal
            return
        self._type_sample_key = key
        self._type_sample_arg = arg
        self._type_sample_note = tr(key).format(arg) if arg is not None else tr(key)

    def _set_container_fields(self, names: tuple[str, ...]) -> None:
        """Store the container field names and render the note in the current language."""
        self._container_names = names
        if names:
            self._container_note = tr(
                "container field(s) {} concatenate descendant text without a separator; "
                "use a leaf path instead"
            ).format(", ".join(names))
        else:
            self._container_note = ""

    def set_source(self, path: Path | str | None) -> None:
        """The document the candidate was found in."""
        self._source = Path(path) if path is not None else None
        self._refresh_regenerate()

    def set_candidate(self, candidate: Candidate | None, index: int | None = None) -> None:
        """The candidate the "From candidate" button regenerates from.

        Both halves are needed: the candidate says what to build a config for, and ``index``
        is the number the CLI takes, which the panel cannot work out for itself -- the view
        row and the report index are different numbers once the table has sorted itself.

        Set by the window when the structure panel's selection changes, so the button is
        only live when there is something to build from.

        A selected candidate also prefills the record path when the box is empty (or
        still holds the previous candidate's path): arriving on this tab after picking a
        candidate used to show an empty record path and a red validation error before
        the user had done anything.
        """
        previous = getattr(self._candidate, "path", None)
        self._candidate = candidate
        self._candidate_index = index
        if candidate is not None:
            path = getattr(candidate, "path", None)
            current = self._record.text().strip()
            if isinstance(path, str) and path and (not current or current == previous):
                self._record.setText(path)
        self._refresh_regenerate()

    def candidate(self) -> Candidate | None:
        return self._candidate

    def candidate_index(self) -> int | None:
        return self._candidate_index

    def _refresh_regenerate(self) -> None:
        self._regenerate.setEnabled(
            self._source is not None
            and self._candidate is not None
            and self._candidate_index is not None
        )

    # -- validation --------------------------------------------------------

    def validate_now(self) -> ValidationResult:
        """Ask the project about the current table and show what it said.

        No ``source`` is passed, so the message carries the default label the module
        defines. Naming the table here as well would be a second place to keep in step
        with it, and the two would drift the moment one was reworded.
        """
        result = validate(
            self._rows,
            record_path=self.record_path(),
            namespaces=self._namespaces or None,
            on_error=self._on_error,
        )
        self._result = result
        self._show(result)
        return result

    def result(self) -> ValidationResult | None:
        return self._result

    def config(self):  # noqa: ANN201 - the type is ExtractionConfig, imported lazily above
        """The validated config, or ``None`` while the table is not acceptable."""
        return self._result.config if self._result is not None else None

    def message_text(self) -> str:
        return self._message.text()

    def invalid_rows(self) -> tuple[int, ...]:
        """Which rows to mark. Empty when the table is acceptable."""
        if self._result is None or self._result.ok or self._result.row_index is None:
            return ()
        return (self._result.row_index,)

    def _show(self, result: ValidationResult) -> None:
        neutral = bool(self._rows) and not self._has_entered_fields()
        hints: dict[int, str] = {}
        if result.ok:
            text = tr("this is a config the CLI accepts — {} fields").format(len(self._rows))
            if self._type_sample_note:
                text = f"{text} · {self._type_sample_note}"
            if self._container_note:
                text = f"{text} · {self._container_note}"
            self._message.setText(text)
            _set_error_state(self._message, False)
        elif neutral:
            # Nothing has been typed yet: the empty row the panel starts with is not a
            # mistake the user made, and a red sentence about a missing record path reads
            # as the tab being broken before anything was tried. An empty table is still
            # the library's error: the user removed every row, which is a real state.
            self._message.setText(
                tr(
                    "Pick a candidate in the structure panel and press From candidate, "
                    "or add a field below."
                )
            )
            _set_error_state(self._message, False)
        else:
            # English keeps the library's own sentence verbatim: it is the contract text
            # the field-table tests pin. Chinese renders the same structured verdict in
            # the interface language, with the row hints below naming the offending row.
            if current_language() == "zh":
                text = self._localized_message(result, neutral=False)
            else:
                text = result.message
            self._message.setText(text)
            _set_error_state(self._message, True)
            if not neutral:
                hints = self._build_row_hints(result)
        self._export.setEnabled(result.ok)
        self._row_hints = hints
        self._show_row_hints(hints)
        self._mark_rows(
            () if neutral and not result.ok else tuple(sorted({*self.invalid_rows(), *hints}))
        )

    def _localized_message(self, result: ValidationResult, *, neutral: bool) -> str:
        del neutral
        if result.error_kind == "duplicateName":
            return tr(
                "duplicate field name(s): {}; a config stores fields by name, so a later "
                "field would replace an earlier one"
            ).format(", ".join(result.params))
        if result.error_kind == "emptyFields":
            return tr("no fields yet: add at least one field")
        if result.error_kind == "recordPath":
            return tr("the record path is required")
        if result.row_hints:
            row, code, params = result.row_hints[0]
            hint = self._hint_text(code, params)
            return tr("row {}: {}").format(row + 1, hint)
        return tr("the field table is not valid yet: {}").format(result.message)

    def _hint_text(self, code: str, params: tuple[str, ...]) -> str:
        if code == "duplicateName":
            name = params[0] if params else ""
            first = params[1] if len(params) > 1 else "1"
            return tr("field name “{}” is already used by row {}").format(name, first)
        if code == "emptyName":
            return tr("field name cannot be empty")
        if code == "emptyPath":
            return tr("field path cannot be empty")
        if code == "badType":
            return tr("type “{}” is not supported").format(params[0] if params else "")
        if code == "badPath":
            return tr(
                "field path is not valid; check for a leading slash, an empty segment "
                "or unsupported XPath"
            )
        return tr("this row is not valid")

    def _build_row_hints(self, result: ValidationResult) -> dict[int, str]:
        hints: dict[int, str] = {}
        for row, code, params in result.row_hints:
            if code == "duplicateName" and params and row + 1 == int(params[1]):
                hints[row] = tr(
                    "field name “{}” is duplicated; rename this row or the other one"
                ).format(params[0])
            else:
                hints[row] = self._hint_text(code, params)
        return hints

    def row_hints(self) -> dict[int, str]:
        """Localized row-level hints for the current validation result."""
        return dict(getattr(self, "_row_hints", {}))

    def _show_row_hints(self, hints: dict[int, str]) -> None:
        lines = [tr("Row {}: {}").format(row + 1, text) for row, text in sorted(hints.items())]
        self._row_hint.setText("\n".join(lines))
        self._row_hint.setVisible(bool(lines))
        for row in range(self._table.rowCount()):
            hint = hints.get(row, "")
            for column in (_COLUMN_NAME, _COLUMN_PATH):
                editor = self._table.cellWidget(row, column)
                if editor is not None:
                    editor.setToolTip(hint)

    def _has_entered_fields(self) -> bool:
        """Whether the table holds any row the user or a candidate has filled in."""
        return any(row.name.strip() or row.path.strip() for row in self._rows)

    def _mark_rows(self, indices: tuple[int, ...]) -> None:
        for row in range(self._table.rowCount()):
            bad = row in indices
            for column in range(self._table.columnCount()):
                widget = self._table.cellWidget(row, column)
                if widget is not None:
                    _set_error_state(widget, bad)

    def _on_edited(self) -> None:
        """Re-validate after any change, unless we are the ones making the change."""
        if self._suspend:
            return
        result = self.validate_now()
        if result.ok:
            self._write_generated_config()
        self.config_changed.emit()

    def _write_generated_config(self) -> None:
        """Keep the generated config file in step with the table the user sees."""
        if self._generated_config is None:
            return
        payload = self.as_config_dict()
        self._generated_config.write_text(
            yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )

    # -- rendering ---------------------------------------------------------

    def _render(self) -> None:
        """Rebuild the table from the data. The widgets never hold the truth."""
        self._suspend = True
        self._table.setRowCount(len(self._rows))
        for index, row in enumerate(self._rows):
            self._table.setCellWidget(index, _COLUMN_NAME, self._name_editor(row.name))
            self._table.setCellWidget(index, _COLUMN_PATH, self._path_editor(row.path))
            self._table.setCellWidget(index, _COLUMN_TYPE, self._type_editor(row.type_name))
            self._table.setCellWidget(index, _COLUMN_REQUIRED, self._required_editor(row.required))
        self._suspend = False

    def _name_editor(self, value: str) -> QLineEdit:
        editor = QLineEdit(value, self)
        editor.textChanged.connect(
            lambda text, widget=editor: self._set_name(self._row_of(widget), text)
        )
        return editor

    def _path_editor(self, value: str) -> QLineEdit:
        editor = QLineEdit(value, self)
        editor.setPlaceholderText("name  or  @id  or  manufacturer/name")
        editor.textChanged.connect(
            lambda text, widget=editor: self._set_path(self._row_of(widget), text)
        )
        return editor

    def _type_editor(self, value: str) -> ComboBox:
        # Deliberately label-free: the items are the config's own type names and are shown
        # as themselves in every language, so display and value are the same string by
        # construction and ``currentText`` cannot drift from what the config receives. The
        # moment a translated label is wanted here, this becomes an addItem-with-data combo
        # like the execution panel's -- the mechanism, not the wording, is the contract.
        editor = ComboBox(self)
        editor.addItems(list(FIELD_TYPE_NAMES))
        if value in FIELD_TYPE_NAMES:
            editor.setCurrentText(value)
        editor.currentTextChanged.connect(
            lambda text, widget=editor: self._set_type(self._row_of(widget), text)
        )
        return editor

    def _required_editor(self, value: bool) -> QCheckBox:
        editor = QCheckBox(self)
        editor.setChecked(value)
        editor.toggled.connect(
            lambda checked, widget=editor: self._set_required(self._row_of(widget), checked)
        )
        return editor

    def _row_of(self, widget: QWidget) -> int:
        """Which row a cell widget is in, asked of the table at call time.

        **At call time, not at connect time.** The editors are built before they are placed
        in the table, so asking when the signal is connected returns -1 for every one of
        them -- which made every edit silently do nothing while the table looked live. The
        widget is the identity that survives a rebuild; the index is looked up fresh.
        """
        for row in range(self._table.rowCount()):
            for column in range(self._table.columnCount()):
                if self._table.cellWidget(row, column) is widget:
                    return row
        return -1

    def _replace(self, index: int, **changes: object) -> None:
        if not 0 <= index < len(self._rows):
            return
        current = self._rows[index]
        self._rows[index] = FieldRow(
            name=changes.get("name", current.name),  # type: ignore[arg-type]
            path=changes.get("path", current.path),  # type: ignore[arg-type]
            type_name=changes.get("type_name", current.type_name),  # type: ignore[arg-type]
            required=bool(changes.get("required", current.required)),
        )

    def _set_name(self, index: int, text: str) -> None:
        self._replace(index, name=text)
        self._on_edited()

    def _set_path(self, index: int, text: str) -> None:
        self._replace(index, path=text)
        self._on_edited()

    def _set_type(self, index: int, text: str) -> None:
        self._replace(index, type_name=text)
        self._on_edited()

    def _set_required(self, index: int, checked: bool) -> None:
        self._replace(index, required=checked)
        self._on_edited()

    def _install_completers(self) -> None:
        for row in range(self._table.rowCount()):
            editor = self._table.cellWidget(row, _COLUMN_PATH)
            if isinstance(editor, QLineEdit) and self._path_choices:
                completer = QCompleter(list(self._path_choices), editor)
                completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                completer.setFilterMode(Qt.MatchFlag.MatchContains)
                editor.setCompleter(completer)

    def completer_count(self, row: int) -> int:
        """How many suggestions the path box in ``row`` has. For tests and for callers."""
        editor = self._table.cellWidget(row, _COLUMN_PATH)
        if isinstance(editor, QLineEdit) and editor.completer() is not None:
            return editor.completer().model().rowCount()
        return 0

    # -- saving ------------------------------------------------------------

    def as_config_dict(self) -> dict[str, object]:
        """The table as the mapping the CLI would read. For saving and for tests."""
        return build_config_dict(
            self._rows,
            record_path=self.record_path(),
            namespaces=self._namespaces or None,
            on_error=self._on_error,
        )

    def valid_config_dict(self) -> dict[str, object] | None:
        """The mapping, but only when the project has accepted it.

        The preview samples with this. Handing over a mapping the CLI would reject would
        make the preview fail with a message the user has already been shown, which reads
        as the preview being broken rather than the config being wrong.
        """
        return self.as_config_dict() if self._result is not None and self._result.ok else None

    # -- ⑧ saved configurations, the two halves the panel was missing ----------

    @property
    def library(self) -> ConfigLibrary | None:
        """Where saved configurations are remembered, or ``None`` when given none."""
        return self._library

    def load_config(self, name: str) -> SavedConfig:
        """Fetch the configuration saved under ``name``.

        Raises:
            RuntimeError: if this panel was given no library to look in.
        """
        if self._library is None:
            raise RuntimeError("this panel has no configuration library")
        return self._library.load(name)

    def recent_configs(self) -> tuple[pathlib.Path, ...]:
        """The recently saved configuration paths, most recent first."""
        if self._library is None:
            return ()
        return self._library.recent()

    def choose_save_path(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("Save config"), "", "YAML (*.yaml);;JSON (*.json);;All files (*)"
        )
        if chosen:
            self.save_config(Path(chosen))

    def save_config(self, path: Path | str) -> None:
        """Write the validated config. Only ever called when validation passed."""
        config = self.config()
        if config is None:
            return
        payload = self.as_config_dict()
        target = Path(path)
        if target.suffix.lower() == ".json":
            target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        else:
            target.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
        self._saved_config = target
        # ⑧'s recent list: remember where this was saved. The library keeps the list.
        if self._library is not None:
            self._library.note_opened(target)
        self.config_saved.emit()

    def saved_config_path(self) -> Path | None:
        """Where the user last saved this config, if they have saved it."""
        return self._saved_config

    # -- dragging rows -----------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt naming)
        """Only our own rows are accepted; a file dropped here is not a field."""
        if event.source() is self._table:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 (Qt naming)
        """Reorder on the data, then rebuild. Qt's own move would leave the widgets."""
        source = self._table.currentRow()
        target = self._table.indexAt(event.position().toPoint()).row()
        if target < 0:
            target = self._table.rowCount() - 1
        self.move_row(source, target)
        event.acceptProposedAction()
