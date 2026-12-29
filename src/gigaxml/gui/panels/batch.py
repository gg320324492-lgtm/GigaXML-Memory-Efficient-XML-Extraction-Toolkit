"""The batch panel: a list of files, and one child process at a time.

**The constraint this panel exists to honour.** "Batch" must not mean "one process doing
many files". The CLI's memory guarantees are per-run: a run holds one document's records
and releases them as it writes. Feeding it several documents would either hold them all at
once -- the thing this project exists to avoid -- or need a second extraction loop inside
the interface, which would be a second implementation of the thing being tested.

So the loop below is deliberately shaped like this: take one job, build one argument list,
start one `CliProcess`, and when it exits take the next. `_start_next` is the only place a
process is created, it creates exactly one, and it is called once per job. That is what
"each file gets its own process" means in code, and `test_gui_batch.py` checks it against
this file rather than taking anybody's word for it.

**The queue itself is in `batch_queue.py` and knows nothing about processes.** This panel
is the half that spawns.
"""

from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.batch_queue import BatchQueue
from gigaxml.gui.widgets import (
    ComboBox,
    EmptyState,
    PageHeader,
    SectionCard,
    StatCard,
    make_button,
    scrollable_content,
)
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.document_info import looks_like_document
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.run_state import RunState, state_of
from gigaxml.workbench.settings import FORMATS

__all__ = ["PUMP_INTERVAL_MS", "BatchPanel"]

#: How often the panel looks at whether the child has finished. The reader thread only sets
#: a flag -- it may not touch a widget -- so something on the UI thread has to notice.
PUMP_INTERVAL_MS = 50

#: The table's columns. Translated where they are displayed, so the constant stays the
#: identity the tests and this file know.
_COLUMNS = ("Source", "State", "Detail")

#: The file extension each output format implies, so ``-o`` and ``--format`` agree; a
#: mismatch fails the run for a reason the user cannot act on from the screen.
#:
#: ★ **Derived from :data:`gigaxml.workbench.settings.FORMATS`, and looked up with ``get`` rather
#: than ``[]``.** It was a literal here *and* in ``addItems`` *and* in ``FORMATS``, so adding
#: a format was a three-place edit; and a newer settings file must not crash a panel, so the
#: lookup cannot raise.
_SUFFIXES = {fmt: f".{fmt}" for fmt in FORMATS}

_STATE_PILL = {
    "done": "success",
    "failed": "error",
    "running": "running",
    "waiting": "idle",
    "skipped": "warning",
}


class BatchPanel(QWidget):
    """Runs a list of documents, one child process each, in order.

    Args:
        state_dir: where a default output directory is derived from. Injected so a test
            does not write into the user's configuration directory.
    """

    #: Emitted with ``(finished, total)`` as the queue advances.
    progress_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._queue = BatchQueue()
        self._process: CliProcess | None = None
        self._outcome: RunResult | None = None
        self.setAcceptDrops(True)

        self._scroll, content = scrollable_content(self, "batch")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        self._header = PageHeader(
            self,
            eyebrow=tr("SCALE · BATCH"),
            title=tr("Run the same job over many documents."),
            description=tr(
                "Each document gets its own process and output directory, one after another."
            ),
            accent=tr("many documents"),
        )
        self._start = make_button(tr("Start"), self, kind="primary", icon_name="play")
        self._start.clicked.connect(self.start)
        self._cancel = make_button(tr("Cancel"), self, kind="danger", icon_name="stop")
        self._cancel.clicked.connect(self.cancel)
        self._cancel.setEnabled(False)
        self._header.add_action(self._start)
        self._header.add_action(self._cancel)
        layout.addWidget(self._header)

        self._stats_widget = QWidget(self)
        stats_layout = QHBoxLayout(self._stats_widget)
        stats_layout.setContentsMargins(0, 0, 0, 0)
        stats_layout.setSpacing(12)
        self._stat_done = StatCard(
            self._stats_widget, label=tr("Done"), value="0", description=tr("completed")
        )
        self._stat_failed = StatCard(
            self._stats_widget, label=tr("Failed"), value="0", description=tr("with errors")
        )
        self._stat_skipped = StatCard(
            self._stats_widget, label=tr("Skipped"), value="0", description=tr("stopped")
        )
        self._stat_waiting = StatCard(
            self._stats_widget, label=tr("Waiting"), value="0", description=tr("in queue")
        )
        for card in (
            self._stat_done,
            self._stat_failed,
            self._stat_skipped,
            self._stat_waiting,
        ):
            stats_layout.addWidget(card, 1)
        layout.addWidget(self._stats_widget)

        self._queue_card = SectionCard(self, title=tr("Queue"))
        self._queue_card.body_layout().setSpacing(10)
        top = QHBoxLayout()
        self._config = QLineEdit(self._queue_card)
        self._config.setPlaceholderText(tr("config file"))
        top.addWidget(QLabel(tr("Config"), self._queue_card))
        top.addWidget(self._config, 2)
        self._format = ComboBox(self._queue_card)
        # From ``FORMATS`` rather than a literal, so this combo and :data:`_SUFFIXES` cannot
        # drift apart. See the note there. Each item carries its value in its data, and the
        # reads below go through ``currentData``: this selection becomes a ``--format``
        # flag and half of an output file name, and the label is the part translation may
        # rewrite.
        for value in FORMATS:
            self._format.addItem(tr(value), value)
        top.addWidget(QLabel(tr("Format"), self._queue_card))
        top.addWidget(self._format, 1)
        self._queue_card.add_layout(top)

        buttons = QHBoxLayout()
        self._add = make_button(
            tr("Add documents…"), self._queue_card, kind="secondary", icon_name="add"
        )
        self._add.clicked.connect(self._choose_documents)
        buttons.addWidget(self._add)
        self._output = QLineEdit(self._queue_card)
        self._output.setPlaceholderText(tr("output directory"))
        buttons.addWidget(self._output, 2)
        self._queue_card.add_layout(buttons)

        self._progress = QProgressBar(self._queue_card)
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._queue_card.add_widget(self._progress)

        self._table = QTableWidget(0, len(_COLUMNS), self._queue_card)
        self._table.setHorizontalHeaderLabels([tr(column) for column in _COLUMNS])
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(36)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(1, 120)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._queue_card.add_widget(self._table, 1)

        self._empty = EmptyState(
            self._queue_card,
            icon="inbox",
            title=tr("No documents queued."),
            description=tr(
                "Add one or more XML documents to run them one at a time, each in its own process."
            ),
            action_text=tr("Add documents…"),
            hint=tr("Each document gets its own output directory."),
        )
        self._empty.action_clicked.connect(self._choose_documents)
        self._queue_card.add_widget(self._empty, 1)

        self._summary = QLabel(tr("No documents queued."), self._queue_card)
        self._queue_card.add_widget(self._summary)
        layout.addWidget(self._queue_card, 1)

        # The only timer this panel owns. It exists to look at a flag the reader thread
        # sets, because that thread may not touch a widget.
        self._pump = QTimer(self)
        self._pump.setInterval(PUMP_INTERVAL_MS)
        self._pump.timeout.connect(self._drain)
        self._refresh()

    # -- building the queue ------------------------------------------------

    def add_documents(self, sources: list[pathlib.Path | str]) -> None:
        """Queue documents. Each gets its own output directory, named after it.

        Separate directories rather than one shared: two runs writing the same directory
        would interleave their manifests and partial files, and the second would look like
        a resume of the first.
        """
        base = pathlib.Path(self._output.text().strip() or ".")
        for source in sources:
            path = pathlib.Path(source)
            self._queue.add(path, base / f"{path.stem}-out")
        self._refresh()

    def _choose_documents(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(
            self, tr("Add documents"), "", "XML (*.xml *.xml.gz)"
        )
        if chosen:
            self.add_documents(list(chosen))

    def queue(self) -> BatchQueue:
        """The queue. Exposed so a test can drive the state machine without a dialog."""
        return self._queue

    # -- running -----------------------------------------------------------

    def build_args(self, job_source: pathlib.Path, job_output: pathlib.Path) -> list[str]:
        """The CLI arguments for one job. Public so the mapping is testable without a process.

        ``job_output`` is a **directory** this panel chose, not a file the user picked, and
        those are not interchangeable. ``-o`` names the file the rows go to, and neither the
        CLI nor the writers create the parent directory -- measured: pointing ``-o`` at a
        directory that does not exist fails with ``cannot open ... .tmp for writing`` before
        a single record is read. The execution panel gets away with passing a user's
        ``getSaveFileName`` choice straight through because the file dialog has already made
        the directory by then. Nothing makes this panel's directories, so this one does.
        """
        return [
            "extract",
            str(job_source),
            "-c",
            self._config.text().strip(),
            "-o",
            # The value, not the label -- twice over: once as the file's suffix, once as
            # the ``--format`` flag. Both reach the CLI and the disk, and neither may
            # follow the language of the interface.
            str(job_output / f"rows{_SUFFIXES.get(self._format.currentData(), '.csv')}"),
            "--format",
            self._format.currentData(),
            "--progress",
        ]

    def start(self) -> None:
        """Begin the queue, if it is not already running."""
        self._start.setEnabled(False)
        self._cancel.setEnabled(True)
        self._start_next()

    def _start_next(self) -> None:
        """Take the next job and start **one** child process for it.

        The single place in this panel that creates a process. One job in, one process out;
        when it exits, this is called again for the job after it. Nothing here hands the
        CLI more than one document.
        """
        job = self._queue.next_job()
        if job is None:
            # ★ **``next_job()`` returns ``None`` for two different reasons.** Nothing left
            # to do, and a job already in flight -- it hands out at most one at a time.
            # Treating both as "the batch is over" was invisible while a ``_finished`` flag
            # was the authority and is a real defect once the child is: stopping the pump
            # mid-job erases a run the panel has not settled and leaves the queue stuck.
            # The in-flight case does nothing; that run's own :meth:`_drain` returns here.
            if self._queue.running is not None:
                return
            self._pump.stop()
            self._start.setEnabled(True)
            self._cancel.setEnabled(False)
            self._process = None
            self._refresh()
            return
        # The one place a job's directory is made. ``add_documents`` only records the name;
        # nothing else creates it, and neither the CLI nor the writers will -- measured: a
        # missing parent directory fails the run at ``open(... .tmp)`` before a single record
        # is read, so a batch that skipped this would fail every job for a reason that has
        # nothing to do with the documents.
        job.output.mkdir(parents=True, exist_ok=True)
        self._outcome = None
        self._refresh()
        process = CliProcess(
            self.build_args(job.source, job.output),
            on_finished=self._note_finished,  # reader thread: record the result only
        )
        self._process = process
        process.start()
        self._pump.start()

    def _note_finished(self, run: RunResult) -> None:
        """Runs on the reader thread. Records the outcome and touches nothing else.

        **No flag, and this panel is the one that needed it least.** A batch job's
        ``_finished_flag`` was a one-shot latch: cleared on the way through
        :meth:`_drain` so the pump would not settle the same job twice. There is no latch
        to keep now, because :meth:`_drain` always ends by handing over -- to the next job
        or, with the queue empty, to nothing at all -- and a panel holding no child reports
        ``IDLE``. The one-shot property falls out of the state rather than being maintained
        beside it.
        """
        self._outcome = run

    @property
    def state(self) -> RunState:
        """Where the job in hand is, as one value.

        Read from the child rather than kept here -- see
        :meth:`gigaxml.gui.panels.execution.ExecutionPanel.state` for why.
        """
        return state_of(self._process)

    def _drain(self) -> None:
        """On the UI thread: if the child has finished, record it and move on."""
        state = self.state
        if not state.is_terminal:
            return
        job = self._queue.running
        outcome = self._outcome
        if job is not None:
            # ★ Read off the state rather than off ``exit_code == 0``, which changes one
            # edge case on purpose: a job that finished in the same instant the user
            # pressed Cancel used to be filed as **ok**, because its exit code said 0 and
            # the code never asked whether anybody had asked it to stop. Recorded as a
            # success it would promise output the user had told the tool to abandon.
            ok = state is RunState.FINISHED
            if ok or outcome is None:
                detail = "" if ok else tr("no result")
            elif state is RunState.INTERRUPTED:
                detail = tr("interrupted")
            else:
                detail = tr("exit {}").format(outcome.exit_code)
            self._queue.note_finished(job, ok=ok, detail=detail)
        self._refresh()
        self._start_next()

    def cancel(self) -> None:
        """Stop what has not started, and stop waiting on what has.

        The running job's process is killed here rather than in the queue: the queue does
        not know there is one.
        """
        self._queue.stop_after_current()
        process = self._process
        if process is not None:
            process.kill()
        self._pump.stop()
        self._start.setEnabled(True)
        self._cancel.setEnabled(False)
        self._refresh()

    def is_running(self) -> bool:
        return self._queue.running is not None

    def refresh(self) -> None:
        """Redraw the table from the queue. Public so a test can assert on the state."""
        self._refresh()

    def _refresh(self) -> None:
        rows = self._queue.rows()
        self._table.setRowCount(len(rows))
        for index, (name, state, detail) in enumerate(rows):
            # The state is a stored value -- it also goes into the queue's JSON -- so the
            # translation happens here, at the moment it becomes a table cell, and never
            # in the queue itself.
            for column, text in enumerate((name, tr(state), detail)):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                if column == 1:
                    item.setForeground(QBrush(QColor(0, 0, 0, 0)))
                self._table.setItem(index, column, item)
            pill = QLabel(tr(state), self._table)
            pill.setObjectName("status_pill")
            pill.setProperty("state", _STATE_PILL.get(state, "idle"))
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._table.setCellWidget(index, 1, pill)
        counts = self._queue.counts()
        finished = counts["done"] + counts["failed"] + counts["skipped"]
        self._stat_done.set_value(f"{counts['done']:,}")
        self._stat_failed.set_value(f"{counts['failed']:,}")
        self._stat_skipped.set_value(f"{counts['skipped']:,}")
        self._stat_waiting.set_value(f"{counts['waiting'] + counts['running']:,}")
        self._progress.setRange(0, max(1, len(rows)))
        self._progress.setValue(finished)
        self._progress.setVisible(bool(rows))
        self._stats_widget.setVisible(bool(rows))
        if rows:
            self._empty.setVisible(False)
            self._table.setVisible(True)
            self._summary.setVisible(True)
            self._summary.setText(
                tr("{} done, {} failed, {} skipped, {} to go").format(
                    counts["done"],
                    counts["failed"],
                    counts["skipped"],
                    counts["waiting"] + counts["running"],
                )
            )
        else:
            self._empty.setVisible(True)
            self._table.setVisible(False)
            self._summary.setVisible(False)
            self._summary.setText(tr("No documents queued."))
        self.progress_changed.emit(finished, len(rows))

    def empty_state(self) -> EmptyState:
        """The empty-state block shown while the queue has no documents."""
        return self._empty

    def is_empty_state_shown(self) -> bool:
        return not self._empty.isHidden()

    # -- dropping several documents ----------------------------------------

    @staticmethod
    def _document_paths(mime: object) -> list[pathlib.Path]:
        urls = getattr(mime, "urls", None)
        if urls is None:
            return []
        found: list[pathlib.Path] = []
        for url in urls():
            if url.isLocalFile():
                path = pathlib.Path(url.toLocalFile())
                if looks_like_document(path):
                    found.append(path)
        return found

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt naming)
        if self._document_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 (Qt naming)
        if self._document_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 (Qt naming)
        paths = self._document_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.add_documents(paths)
        event.acceptProposedAction()

    # -- the panel contract ------------------------------------------------

    def shutdown(self) -> None:
        """Idempotent, and it kills the child and stops the timer.

        Both, and in that order, because a timer left running fires into a panel nobody is
        looking at and a child left running outlives the window that started it -- which is
        the bug the twenty-eight round quality line was spent on.
        """
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        process = self._process
        self._process = None
        if process is not None:
            process.kill()
        self._pump.stop()
