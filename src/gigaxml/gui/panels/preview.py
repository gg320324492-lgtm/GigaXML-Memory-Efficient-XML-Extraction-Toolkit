"""The preview panel: what the first N records actually look like.

**Why a child process and a temporary file.** ``sample`` has no stdout mode -- ``-o -`` is
refused outright -- so a preview is: run the CLI with ``-o <somewhere>``, then read that
file back. The alternative, reading the document here, is the one thing this application
exists not to do.

**The rejected tab is fed by the child too.** ``sample`` writes ``rejected.jsonl`` beside
its output when the config says ``on_error: quarantine``, and names it in the summary. The
panel reads that file; it does not decide what counts as a rejection, and it does not
infer rejections from a count.

**The tab is always there, and says which case it is.** A tab that vanishes when there is
nothing to show leaves the user unable to tell "nothing was rejected" from "this build has
no such feature". Its label carries the count, and its body says so in words.

**The sampling mechanism is shared.** The structure panel asks for example values through
the same :mod:`gigaxml.workbench.sampling` functions, so the two are one implementation rather
than two that agree today.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.widgets import (
    EmptyState,
    ErrorCard,
    PageHeader,
    SectionCard,
    SpinBox,
    make_button,
    scrollable_content,
)
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.run_state import RunState, state_of
from gigaxml.workbench.sampling import (
    SampledTable,
    discard_run_directory,
    make_run_directory,
    read_rejected,
    sample_args,
    table_from,
)

#: How often the UI thread drains what the reader thread collected. Matches the other
#: panels; the reasoning is in :mod:`gigaxml.gui.panels.execution`.
PUMP_INTERVAL_MS = 50

#: The rejected file's columns, in the order ``sample`` writes them.
REJECTED_HEADERS = ["index", "record_path", "error", "field", "raw", "message"]


class PreviewPanel(QWidget):
    """Sample the current config and show the rows it produces."""

    #: Emitted when the error card asks to go to the field panel.
    fields_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source: Path | None = None
        self._config: dict[str, object] | None = None
        self._process: CliProcess | None = None
        self._run_result: RunResult | None = None
        #: Which run the answer in hand belongs to. Pressing Preview again replaces the run
        #: in flight, and the answer that arrives for the old one must not be applied to
        #: the new one's settings.
        self._generation = 0
        self._finished_generation = 0
        self._table: SampledTable | None = None
        self._run_directory: Path | None = None
        self._output: Path | None = None

        self._build()
        # Set the initial state here rather than relying on a first notification: the
        # field panel announces its (empty, and therefore unacceptable) table during its
        # own construction, which happens before the window has connected anything, so
        # that announcement is never heard.
        self._refresh_readiness()

        self._pump = QTimer(self)
        self._pump.setInterval(PUMP_INTERVAL_MS)
        self._pump.timeout.connect(self._drain)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        self._scroll, content = scrollable_content(self, "preview")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("STEP 04 · PREVIEW"),
            title=tr("See the first rows before you run."),
            description=tr(
                "Sample a few records with the current config. Nothing is written to your output."
            ),
            accent=tr("before you run"),
        )
        self._run = make_button(tr("Preview"), self, kind="primary", icon_name="play")
        self._run.clicked.connect(self.preview)
        self._cancel = make_button(tr("Cancel"), self, kind="ghost", icon_name="stop")
        self._cancel.clicked.connect(self.cancel)
        self._cancel.setEnabled(False)
        self._header.add_action(self._run)
        self._header.add_action(self._cancel)
        layout.addWidget(self._header)

        self._controls_card = SectionCard(self, title=tr("Sample settings"))
        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr("rows"), self._controls_card))
        self._limit = SpinBox(self._controls_card)
        self._limit.setRange(1, 1_000_000)
        self._limit.setValue(5)
        self._limit.setToolTip(tr("How many records to sample, passed to `sample -n`."))
        controls.addWidget(self._limit)
        self._status = QLabel(tr("nothing sampled yet"), self._controls_card)
        self._status.setObjectName("preview_status")
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        controls.addWidget(self._status, 1)
        self._controls_card.add_layout(controls)
        layout.addWidget(self._controls_card)

        self._error_card = ErrorCard(self, title=tr("Preview failed"))
        self._error_card.add_action(tr("Retry"), self.preview, kind="primary")
        self._error_card.add_action(tr("Go to Fields"), self.fields_requested.emit)
        layout.addWidget(self._error_card)

        self._output_card = SectionCard(self, title=tr("Sample output"))
        self._tabs = QTabWidget(self._output_card)
        self._tabs.setObjectName("preview_tabs")

        rows_page = QWidget(self._tabs)
        rows_layout = QVBoxLayout(rows_page)
        self._rows = QTableWidget(0, 0, self._tabs)
        self._rows.setObjectName("preview_table")
        self._rows.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._rows.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._rows.setVisible(False)
        rows_layout.addWidget(self._rows)
        self._empty = EmptyState(
            rows_page,
            icon="preview",
            title=tr("Nothing sampled yet."),
            description=tr(
                "Press Preview to sample the first rows with the current config. "
                "Nothing is written to your output."
            ),
            action_text=tr("Preview"),
            hint=tr("The row limit and the config decide what is sampled."),
        )
        self._empty.action_clicked.connect(self.preview)
        rows_layout.addWidget(self._empty)
        self._tabs.addTab(rows_page, tr("Sample"))

        rejected_page = QWidget(self._tabs)
        rejected_layout = QVBoxLayout(rejected_page)
        self._rejected_note = QLabel("", self._tabs)
        self._rejected_note.setObjectName("rejected_note")
        self._rejected_note.setWordWrap(True)
        rejected_layout.addWidget(self._rejected_note)
        self._rejected = QTableWidget(0, len(REJECTED_HEADERS), self._tabs)
        self._rejected.setObjectName("rejected_table")
        self._rejected.setHorizontalHeaderLabels(REJECTED_HEADERS)
        self._rejected.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._rejected.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        rejected_layout.addWidget(self._rejected)
        self._tabs.addTab(rejected_page, "Rejected (0)")
        self._output_card.add_widget(self._tabs, 1)
        layout.addWidget(self._output_card, 1)

        self._set_rejected_label(0)

    # -- what is being sampled --------------------------------------------

    def set_source(self, path: Path | str | None) -> None:
        self._source = Path(path) if path is not None else None
        self._refresh_readiness()

    def source(self) -> Path | None:
        return self._source

    def set_config(self, payload: dict[str, object] | None) -> None:
        """The config to sample, as the mapping the CLI would read."""
        self._config = dict(payload) if payload else None
        self._refresh_readiness()

    def config(self) -> dict[str, object] | None:
        return self._config

    def set_limit(self, limit: int) -> None:
        self._limit.setValue(limit)

    def limit(self) -> int:
        return self._limit.value()

    def _refresh_readiness(self) -> None:
        ready = self._source is not None and self._config is not None
        self._run.setEnabled(ready)
        self._empty.action_button().setEnabled(ready)
        if ready:
            # Only replaces a "waiting for" message, so a finished run's summary is not
            # wiped out by an unrelated refresh. Both waiting templates begin with the
            # same prefix, which is what makes matching on one of them enough.
            if self._status.text().startswith(tr("waiting for {} and {}").split("{}")[0]):
                self._status.setText(tr("ready to preview"))
            return
        missing = []
        if self._source is None:
            missing.append(tr("a document"))
        if self._config is None:
            missing.append(tr("a config the CLI accepts"))
        if len(missing) == 1:
            self._status.setText(tr("waiting for {}").format(missing[0]))
        else:
            self._status.setText(tr("waiting for {} and {}").format(missing[0], missing[1]))

    # -- running -----------------------------------------------------------

    def preview(self) -> None:
        """Start ``sample``. Returns as soon as the child is started.

        Pressing Preview while one is running means "sample with the settings as they are
        now", so the run in flight is stopped and replaced rather than ignored. Ignoring
        reads as the button being broken: the user changes the limit, presses it, and
        nothing happens. Same shape as the field panel's "From candidate", and the same two
        parts -- the generation decides which answer is the right one, the cancellation
        decides that the other one stops running.
        """
        if self._source is None or self._config is None:
            self._refresh_readiness()
            return
        self._cancel_run()
        self._generation += 1
        generation = self._generation

        self._run_result = None
        self._table = None
        self._clear_tables()
        self._error_card.clear()
        self._status.setText(tr("sampling…"))
        self._run.setEnabled(False)
        self._cancel.setEnabled(True)

        # One directory at a time. A session that previews fifty times should leave one
        # directory behind, not fifty, and the one it leaves is the one whose files the
        # rejected tab is reading.
        discard_run_directory(self._run_directory)
        self._run_directory = make_run_directory()
        config_path = self._run_directory / "config.yaml"
        _write_config(config_path, self._config)
        # The suffix is not decoration: `sample` infers the format from it and refuses to
        # guess, so this has to be one it knows.
        self._output = self._run_directory / "sample.csv"

        process = CliProcess(
            sample_args(self._source, config_path, self._limit.value(), self._output),
            # reader thread: record only
            on_finished=lambda run, gen=generation: self._note_finished(run, gen),
        )
        self._process = process
        process.start()
        self._pump.start()

    def _cancel_run(self) -> None:
        """Stop the run in flight, if there is one.

        ``CliProcess.kill`` waits for the reader thread, so by the time this returns the
        previous run's callback has already been delivered -- which is what lets the caller
        start the next one without the two answers racing for the same slot.
        """
        process = self._process
        if process is None:
            return
        process.kill()
        self._process = None
        self._pump.stop()

    def _note_finished(self, run: RunResult, generation: int) -> None:
        """Reader thread. Records the outcome; touches no widget.

        **No flag, and the generation stays.** The two are different questions and were
        briefly one pile: ``_finished`` said *did it end* and ``_finished_generation`` said
        *whose ending is it*. The first now lives on the child, as its state; the second
        has no equivalent anywhere else, because a callback that has already been
        delivered cannot be un-delivered and a stale answer is a question about *which run*
        rather than about whether one finished.
        """
        self._run_result = run
        self._finished_generation = generation

    @property
    def state(self) -> RunState:
        """Where the sample in hand is, as one value.

        Read from the child rather than kept here -- see
        :meth:`gigaxml.gui.panels.execution.ExecutionPanel.state` for why, and
        :func:`gigaxml.workbench.run_state.state_of` for what a panel holding no child says.
        """
        return state_of(self._process)

    def shutdown(self) -> None:
        """Give up what the window cannot clean up when it closes.

        **Qt does not deliver ``closeEvent`` to a child widget.** Closing the window hides
        and destroys the panels rather than closing them, so without this a panel that is
        only hidden keeps its child process running, keeps its pump firing at a window
        nobody is looking at, and keeps the directory that child wrote in. Measured: a test
        session leaves ``gigaxml-preview-*`` and ``gigaxml-examples-*`` directories behind,
        each holding a finished run's ``run-report.json``, because nothing ever discarded
        the last one -- and the reader threads of those abandoned children are still alive
        while the next test runs.
        """
        # Idempotent: the window closes this panel and a test may also close the
        # panel itself, and both routes land here. Without this, anything that
        # destroys the C++ objects (deleteLater, say) runs twice, and the second
        # pass touches what the first one freed.
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        self._cancel_run()
        discard_run_directory(self._run_directory)
        self._run_directory = None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        """Also correct when the panel itself is closed, as a test may do."""
        self.shutdown()
        super().closeEvent(event)

    def cancel(self) -> None:
        if self._process is None:
            return
        self._cancel.setEnabled(False)
        self._status.setText(tr("cancelling…"))
        self._process.kill()

    def is_running(self) -> bool:
        return self._process is not None and self._process.is_running

    def pid(self) -> int | None:
        return None if self._process is None else self._process.pid

    def run_result(self) -> RunResult | None:
        return self._run_result

    def sampled(self) -> SampledTable | None:
        return self._table

    def run_directory(self) -> Path | None:
        return self._run_directory

    def restore_sample(self, sampled: SampledTable | None) -> None:
        """Show a sample the old window already had, without starting a child."""
        if sampled is None:
            return
        self._table = sampled
        self._fill(sampled)
        self._status.setText(self._describe(sampled))

    # -- the UI-thread pump ------------------------------------------------

    def _drain(self) -> None:
        # ★ Asked of the state, not of a flag the reader thread set. A pump that keeps
        # firing after a stale answer is dropped is the pre-existing behaviour and is left
        # alone: the new run that replaced it stops the pump when it settles.
        if not self.state.is_terminal:
            return
        if self._finished_generation != self._generation:
            # Recorded for a run the user has replaced since. ``kill`` guarantees the
            # callback has been delivered before the next run starts, so this is about the
            # gap between the answer arriving and the UI thread getting a turn -- the user
            # can press Preview again in that window.
            return
        self._pump.stop()
        self._finish()

    def _finish(self) -> None:
        run = self._run_result
        self._refresh_readiness()
        self._cancel.setEnabled(False)
        if run is None:
            return
        if self.state is RunState.CANCELLED:
            self._status.setText(tr("cancelled"))
            return
        if self.state is RunState.INTERRUPTED:
            self._status.setText(tr("sample was interrupted"))
            return
        if self._output is None:
            return
        sampled = table_from(run.summary, self._output)
        self._table = sampled
        self._fill(sampled)
        if not run.ok:
            first = next((line for line in run.warnings if line.strip()), None)
            detail = first or tr("sample failed with exit code {}").format(run.exit_code)
            self._status.setText(tr("sample failed"))
            self._error_card.set_error(detail, title=tr("Preview failed"))
            return
        self._error_card.clear()
        self._status.setText(self._describe(sampled))

    def _describe(self, sampled: SampledTable) -> str:
        parts = [tr("{} row(s) shown").format(sampled.row_count)]
        if sampled.written != sampled.row_count:
            parts.append(tr("the CLI wrote {}").format(sampled.written))
        if sampled.rejected:
            parts.append(tr("{} rejected").format(sampled.rejected))
        if sampled.short_of_request:
            parts.append(tr("the document ran out before the limit"))
        return "  ·  ".join(parts)

    # -- filling the tables ------------------------------------------------

    def _clear_tables(self) -> None:
        self._rows.setRowCount(0)
        self._rows.setColumnCount(0)
        self._rejected.setRowCount(0)
        self._rejected_note.setText("")
        self._set_rejected_label(0)
        self._show_empty(True)

    def _show_empty(self, empty: bool) -> None:
        """Show the guidance block instead of a blank grid until a sample arrives."""
        self._empty.setVisible(empty)
        self._rows.setVisible(not empty)

    def empty_state(self) -> EmptyState:
        """The block shown before anything has been sampled."""
        return self._empty

    def error_card(self) -> ErrorCard:
        return self._error_card

    def _fill(self, sampled: SampledTable) -> None:
        self._show_empty(False)
        self._rows.setColumnCount(len(sampled.headers))
        self._rows.setHorizontalHeaderLabels(list(sampled.headers))
        self._rows.setRowCount(len(sampled.rows))
        for row, values in enumerate(sampled.rows):
            for column, value in enumerate(values):
                self._rows.setItem(row, column, QTableWidgetItem(value))

        entries = read_rejected(sampled.rejected_path)
        self._fill_rejected(entries)

    def _fill_rejected(self, entries: tuple[dict[str, str], ...]) -> None:
        self._set_rejected_label(len(entries))
        self._rejected.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            for column, header in enumerate(REJECTED_HEADERS):
                self._rejected.setItem(row, column, QTableWidgetItem(entry.get(header, "")))
        if entries:
            self._rejected_note.setText("")
            return
        # Said in words, because an empty grid does not distinguish "nothing was rejected"
        # from "the rejections were not collected".
        self._rejected_note.setText(
            tr(
                "No records were rejected in this sample. Rejections are only collected when "
                "the config sets on_error: quarantine, and only if some record fails to "
                "extract."
            )
        )

    def _set_rejected_label(self, count: int) -> None:
        self._tabs.setTabText(1, tr("Rejected ({})").format(count))

    # -- what the widgets are showing --------------------------------------

    def status_text(self) -> str:
        return self._status.text()

    def headers(self) -> tuple[str, ...]:
        return tuple(
            self._rows.horizontalHeaderItem(column).text()
            for column in range(self._rows.columnCount())
        )

    def table_row_count(self) -> int:
        return self._rows.rowCount()

    def cell(self, row: int, column: int) -> str:
        item = self._rows.item(row, column)
        return item.text() if item is not None else ""

    def rejected_row_count(self) -> int:
        return self._rejected.rowCount()

    def rejected_tab_label(self) -> str:
        return self._tabs.tabText(1)

    def rejected_note_text(self) -> str:
        return self._rejected_note.text()

    def rejected_cell(self, row: int, column: int) -> str:
        item = self._rejected.item(row, column)
        return item.text() if item is not None else ""


def _write_config(path: Path, payload: dict[str, object]) -> None:
    """Write the config the child will read. YAML, which is what ``sample -c`` expects."""
    import yaml

    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
