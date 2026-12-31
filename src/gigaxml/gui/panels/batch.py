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

import json
import pathlib

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.batch_queue import BatchQueue, JobState
from gigaxml.gui.panels.results import format_elapsed
from gigaxml.gui.widgets import (
    ComboBox,
    EmptyState,
    PageHeader,
    PathLineEdit,
    SectionCard,
    StatCard,
    copy_path_button,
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
    "cancelled": "warning",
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
        self._config = PathLineEdit(self._queue_card)
        self._config.setPlaceholderText(tr("config file"))
        self._config.textChanged.connect(self._on_config_edited)
        top.addWidget(QLabel(tr("Config"), self._queue_card))
        top.addWidget(self._config, 2)
        self._config_copy = copy_path_button(self._config, self._queue_card)
        top.addWidget(self._config_copy)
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
        buttons.addWidget(QLabel(tr("Output directory"), self._queue_card))
        self._output = PathLineEdit(self._queue_card)
        self._output.setPlaceholderText(tr("output directory"))
        self._output.textChanged.connect(self._on_output_edited)
        buttons.addWidget(self._output, 2)
        self._output_copy = copy_path_button(self._output, self._queue_card)
        buttons.addWidget(self._output_copy)
        self._queue_card.add_layout(buttons)
        self._config_error = QLabel("", self._queue_card)
        self._config_error.setObjectName("batch_error")
        self._config_error.setWordWrap(True)
        self._config_error.setVisible(False)
        self._queue_card.add_widget(self._config_error)
        self._output_error = QLabel("", self._queue_card)
        self._output_error.setObjectName("batch_error")
        self._output_error.setWordWrap(True)
        self._output_error.setVisible(False)
        self._queue_card.add_widget(self._output_error)

        queue_actions = QHBoxLayout()
        self._remove = make_button(
            tr("Remove selected"), self._queue_card, kind="ghost", icon_name="delete"
        )
        self._remove.clicked.connect(self.remove_selected)
        self._retry = make_button(
            tr("Retry failed"), self._queue_card, kind="ghost", icon_name="refresh"
        )
        self._retry.clicked.connect(self.retry_failed)
        self._clear = make_button(
            tr("Clear finished"), self._queue_card, kind="ghost", icon_name="check"
        )
        self._clear.clicked.connect(self.clear_finished)
        self._reset = make_button(
            tr("Reset all"), self._queue_card, kind="ghost", icon_name="refresh"
        )
        self._reset.clicked.connect(self.reset_queue)
        for button in (self._remove, self._retry, self._clear, self._reset):
            queue_actions.addWidget(button)
        queue_actions.addStretch(1)
        self._queue_card.add_layout(queue_actions)

        self._message = QLabel("", self._queue_card)
        self._message.setObjectName("batch_message")
        self._message.setWordWrap(True)
        self._message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._message.setVisible(False)
        self._queue_card.add_widget(self._message)

        self._progress = QProgressBar(self._queue_card)
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._queue_card.add_widget(self._progress)

        self._table = QTableWidget(0, len(_COLUMNS), self._queue_card)
        self._table.setHorizontalHeaderLabels([tr(column) for column in _COLUMNS])
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._update_controls)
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

        **Nothing is created here.** The output directory is resolved when the queue
        starts, from the field as it is then: adding a document with the output box empty
        used to point it at the process's current directory and create a stray folder
        there before the user had chosen anything.
        """
        base = self._output_base()
        for source in sources:
            path = pathlib.Path(source)
            self._queue.add(path, self._output_for(path, base))
        self._refresh()

    def _output_base(self) -> pathlib.Path:
        text = self._output.text().strip()
        return pathlib.Path(text) if text else pathlib.Path()

    @staticmethod
    def _output_for(source: pathlib.Path, base: pathlib.Path) -> pathlib.Path:
        return base / f"{source.stem}-out"

    def _sync_outputs(self) -> None:
        """Point waiting jobs at the output directory as it is typed now.

        A queued job used to keep the directory chosen when it was added, so correcting
        the output box afterwards changed nothing for the rows already in the table.
        Finished jobs keep the path they actually wrote to.
        """
        base = self._output_base()
        changed = False
        for job in self._queue.jobs:
            if job.state is JobState.WAITING:
                target = self._output_for(job.source, base)
                if job.output != target:
                    job.output = target
                    changed = True
        if changed:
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
        """Begin the queue, if it is not already running.

        Everything the jobs need is checked here, before the first child is started, and
        the problem is said in words the user can act on: an empty config box, a config
        path that is not there, no output directory. Starting anyway gave the first job a
        child that exited 1 and a row whose whole detail was "exit 1".
        """
        if self.is_running():
            return
        problem, field = self._ready_problem()
        if problem is not None:
            self._set_field_error(field, problem)
            self._set_message(problem, visible=field is None)
            self._refresh()
            return
        self._clear_field_errors()
        self._sync_outputs()
        self._set_message("")
        self._start.setEnabled(False)
        self._cancel.setEnabled(True)
        self._start_next()

    def _check_ready(self) -> str | None:
        """Why the queue cannot start, or ``None`` when it can.

        Also marks queued sources that no longer exist as skipped, so a queue holding one
        deleted file does not fail on it halfway through the batch.
        """
        problem, _field = self._ready_problem()
        return problem

    def _ready_problem(self) -> tuple[str | None, QWidget | None]:
        waiting = [job for job in self._queue.jobs if job.state is JobState.WAITING]
        if not waiting:
            if not self._queue.jobs:
                return tr("Add at least one document to the queue before starting."), None
            return (
                tr("No jobs are waiting. Use Retry failed or Reset all to run them again."),
                None,
            )
        config = self._config.text().strip()
        if not config:
            return tr("Choose a config file before starting."), self._config
        if not pathlib.Path(config).is_file():
            return tr("Config file not found: {}").format(config), self._config
        output = self._output.text().strip()
        if not output:
            return tr("Choose an output directory before starting."), self._output
        base = pathlib.Path(output)
        if base.exists() and base.is_file():
            return (
                tr("The output path is a file, not a directory: {}").format(output),
                self._output,
            )
        missing = [job for job in waiting if not job.source.is_file()]
        for job in missing:
            self._queue.skip(job, tr("source not found: {}").format(job.source))
        if len(missing) == len(waiting):
            return tr("None of the queued documents exist on disk."), None
        return None, None

    def _on_config_edited(self) -> None:
        self._clear_one_field_error(self._config, self._config_error)

    def _on_output_edited(self) -> None:
        self._clear_one_field_error(self._output, self._output_error)
        self._sync_outputs()

    @staticmethod
    def _set_widget_error(field: QWidget | None, error: bool) -> None:
        if field is None:
            return
        field.setProperty("state", "error" if error else "")
        field.style().unpolish(field)
        field.style().polish(field)

    def _clear_one_field_error(self, field: QWidget, label: QLabel) -> None:
        label.setText("")
        label.setVisible(False)
        self._set_widget_error(field, False)

    def _clear_field_errors(self) -> None:
        self._clear_one_field_error(self._config, self._config_error)
        self._clear_one_field_error(self._output, self._output_error)

    def _set_field_error(self, field: QWidget | None, message: str) -> None:
        self._clear_field_errors()
        if field is self._config:
            self._config_error.setText(message)
            self._config_error.setVisible(True)
            self._set_widget_error(self._config, True)
        elif field is self._output:
            self._output_error.setText(message)
            self._output_error.setVisible(True)
            self._set_widget_error(self._output, True)
        if field is not None:
            field.setFocus()
            self._scroll.ensureWidgetVisible(field)

    def _start_next(self) -> None:
        """Take the next job and start **one** child process for it.

        The single place in this panel that creates a process. One job in, one process out;
        when it exits, this is called again for the job after it. Nothing here hands the
        CLI more than one document.
        """
        while True:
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
                self._process = None
                self._refresh()
                return
            # The one place a job's directory is made. ``add_documents`` only records the name;
            # nothing else creates it, and neither the CLI nor the writers will -- measured: a
            # missing parent directory fails the run at ``open(... .tmp)`` before a single record
            # is read, so a batch that skipped this would fail every job for a reason that has
            # nothing to do with the documents. A directory that cannot be made is this job's
            # failure, said in words, and the queue moves on to the next one.
            try:
                job.output.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._queue.note_finished(
                    job, ok=False, detail=tr("cannot create output directory: {}").format(exc)
                )
                self._refresh()
                continue
            self._outcome = None
            self._refresh()
            process = CliProcess(
                self.build_args(job.source, job.output),
                on_finished=self._note_finished,  # reader thread: record the result only
            )
            self._process = process
            process.start()
            self._pump.start()
            return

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
            if state is RunState.CANCELLED:
                self._queue.note_cancelled(job, tr("cancelled"))
            else:
                ok = state is RunState.FINISHED
                if ok:
                    detail = self._success_detail(job, outcome)
                elif outcome is None:
                    detail = tr("no result")
                elif state is RunState.INTERRUPTED:
                    detail = tr("interrupted")
                else:
                    detail = self._failure_detail(outcome)
                self._queue.note_finished(job, ok=ok, detail=detail)
        self._refresh()
        self._start_next()

    @staticmethod
    def _success_detail(job, outcome: RunResult | None) -> str:  # noqa: ANN001
        """Rows, elapsed time and output file for a completed row."""
        rows = None
        elapsed = None
        output = None
        summary = (
            outcome.summary if outcome is not None and isinstance(outcome.summary, dict) else {}
        )
        rows = summary.get("rows")
        elapsed = summary.get("elapsed_seconds")
        output = summary.get("output")
        report = job.output / "run-report.json"
        if report.is_file():
            try:
                payload = json.loads(report.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            if isinstance(payload, dict):
                rows = payload.get("rows", rows)
                elapsed = payload.get("elapsed_seconds", elapsed)
                output = payload.get("output", output)
        parts: list[str] = []
        if isinstance(rows, int):
            parts.append(tr("{} rows").format(f"{rows:,}"))
        if isinstance(elapsed, (int, float)):
            formatted = format_elapsed(float(elapsed))
            if formatted:
                parts.append(formatted)
        if isinstance(output, str) and output:
            parts.append(pathlib.Path(output).name)
        return " · ".join(parts) if parts else tr("done")

    @staticmethod
    def _failure_detail(outcome: RunResult) -> str:
        """``exit 1: <the CLI's own message>`` rather than just the exit code.

        The CLI writes why a run failed to stderr, and a row that says only "exit 1"
        leaves the user with nothing to act on. Progress lines are skipped: what is
        wanted here is the warning/error line, not the last progress tick.
        """
        base = tr("exit {}").format(outcome.exit_code)
        first = next((line.strip() for line in outcome.warnings if line.strip()), "")
        if not first:
            return base
        if len(first) > 160:
            first = first[:157] + "…"
        return f"{base}: {first}"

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
        # The killed child is terminal, so settle its job rather than leaving it RUNNING
        # for ever -- a queue with a phantom running job could never start again.
        self._drain()
        self._refresh()

    def is_running(self) -> bool:
        return self._queue.running is not None

    def refresh(self) -> None:
        """Redraw the table from the queue. Public so a test can assert on the state."""
        self._refresh()

    # -- queue actions -----------------------------------------------------

    def _selected_job(self):  # noqa: ANN202 - a Job, or None
        row = self._table.currentRow()
        if 0 <= row < len(self._queue.jobs):
            return self._queue.jobs[row]
        return None

    def remove_selected(self) -> bool:
        """Drop the row the user selected, unless it is the one running."""
        job = self._selected_job()
        if job is None or not self._queue.remove(job):
            return False
        self._set_message("")
        self._refresh()
        return True

    def clear_finished(self) -> int:
        """Drop the jobs that succeeded, keeping failures and skipped rows."""
        removed = self._queue.clear_finished()
        if removed:
            self._refresh()
        return removed

    def retry_failed(self) -> int:
        """Put failed jobs back in the queue without touching the successes."""
        if self.is_running():
            return 0
        count = self._queue.retry_failed()
        if count:
            self._set_message("")
            self._refresh()
        return count

    def reset_queue(self) -> None:
        """Put every job back to waiting, for a fresh pass over the same list."""
        if self.is_running():
            return
        self._queue.reset()
        self._set_message("")
        self._refresh()

    def snapshot_state(self) -> dict[str, object]:
        """The controls and the queue, for a window rebuilt in another language."""
        return {
            "config": self._config.text(),
            "output": self._output.text(),
            "format": self._format.currentData(),
            "jobs": [(job.source, job.output, job.state, job.detail) for job in self._queue.jobs],
        }

    def restore_state(self, state: dict[str, object]) -> None:
        """Put back a state taken by :meth:`snapshot_state` (language switch)."""
        config = state.get("config")
        if isinstance(config, str):
            self._config.setText(config)
        output = state.get("output")
        if isinstance(output, str):
            self._output.setText(output)
        fmt = state.get("format")
        if isinstance(fmt, str):
            index = self._format.findData(fmt)
            if index >= 0:
                self._format.setCurrentIndex(index)
        jobs = state.get("jobs")
        if isinstance(jobs, list):
            for entry in jobs:
                if not isinstance(entry, tuple) or len(entry) != 4:
                    continue
                source, target, job_state, detail = entry
                if not isinstance(source, pathlib.Path) or not isinstance(target, pathlib.Path):
                    continue
                job = self._queue.add(source, target)
                if job_state is JobState.RUNNING:
                    job.state = JobState.CANCELLED
                    job.detail = tr("cancelled")
                elif isinstance(job_state, JobState):
                    job.state = job_state
                    job.detail = self._localize_detail(str(detail))
        self._refresh()

    @staticmethod
    def _localize_detail(detail: str) -> str:
        """Render a stored detail in the interface's current language.

        ``cancelled`` is the one detail with no data in it -- the queue stores the raw
        word and the row shows it translated, so a window rebuilt in another language
        does not inherit the old language's text.
        """
        if detail in {"cancelled", "已取消"}:
            return tr("cancelled")
        return detail

    def _set_message(self, text: str, *, visible: bool = True) -> None:
        self._message.setText(text)
        self._message.setProperty("state", "error" if text else "")
        self._message.style().unpolish(self._message)
        self._message.style().polish(self._message)
        self._message.setVisible(bool(text) and visible)

    def message_text(self) -> str:
        """The validation message shown above the queue, or ``""``."""
        return self._message.text()

    def _update_controls(self) -> None:
        """Enable each queue button only when its action makes sense.

        Start with an empty queue used to be clickable and did nothing; now it is
        disabled, and so is Cancel unless a job is running.
        """
        if not hasattr(self, "_reset"):
            return
        running = self._queue.running is not None
        counts = self._queue.counts()
        selected = self._selected_job()
        self._start.setEnabled(not running and counts["waiting"] > 0)
        self._cancel.setEnabled(running)
        self._remove.setEnabled(selected is not None and selected.state is not JobState.RUNNING)
        self._retry.setEnabled(not running and counts["failed"] > 0)
        self._clear.setEnabled(counts["done"] > 0)
        self._reset.setEnabled(
            not running and any(job.state is not JobState.WAITING for job in self._queue.jobs)
        )

    def _refresh(self) -> None:
        rows = self._queue.rows()
        self._table.setRowCount(len(rows))
        for index, (name, state, detail) in enumerate(rows):
            # The state is a stored value -- it also goes into the queue's JSON -- so the
            # translation happens here, at the moment it becomes a table cell, and never
            # in the queue itself.
            shown_detail = self._localize_detail(detail)
            for column, text in enumerate((name, tr(state), shown_detail)):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                if column == 1:
                    item.setForeground(QBrush(QColor(0, 0, 0, 0)))
                elif column == 2 and text:
                    item.setToolTip(text)
                self._table.setItem(index, column, item)
            # Reuse the cell's label across refreshes. Creating a new one and handing it
            # to setCellWidget left the previous label alive as a child of the table, so
            # repeated refreshes stacked identical pills on top of one another -- and a
            # hidden-page refresh left a stale label painted over a neighbouring cell.
            existing = self._table.cellWidget(index, 1)
            if isinstance(existing, QLabel) and existing.objectName() == "status_pill":
                pill = existing
            else:
                pill = QLabel(self._table)
                pill.setObjectName("status_pill")
                pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
                pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self._table.setCellWidget(index, 1, pill)
            pill.setText(tr(state))
            pill.setProperty("state", _STATE_PILL.get(state, "idle"))
            pill.style().unpolish(pill)
            pill.style().polish(pill)
        live = {id(self._table.cellWidget(row, 1)) for row in range(len(rows))}
        for label in self._table.findChildren(QLabel, "status_pill"):
            if id(label) not in live:
                label.setParent(None)
                label.deleteLater()
        counts = self._queue.counts()
        stopped = counts["skipped"] + counts["cancelled"]
        finished = counts["done"] + counts["failed"] + stopped
        self._stat_done.set_value(f"{counts['done']:,}")
        self._stat_failed.set_value(f"{counts['failed']:,}")
        self._stat_skipped.set_value(f"{stopped:,}")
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
                    stopped,
                    counts["waiting"] + counts["running"],
                )
            )
        else:
            self._empty.setVisible(True)
            self._table.setVisible(False)
            self._summary.setVisible(False)
            self._summary.setText(tr("No documents queued."))
        self._update_controls()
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
