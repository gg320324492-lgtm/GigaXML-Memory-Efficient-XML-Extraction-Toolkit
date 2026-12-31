"""The execution panel: run an extraction and show what it is doing.

**The one rule that shapes this file.** ``CliProcess`` calls back on its reader thread.
Qt widgets belong to the thread that created them, so touching one from that callback is
undefined behaviour -- and the failure mode is not a crash but a window that never
updates again, which is the exact thing this application exists to avoid. So the
callbacks do nothing but append to a list and set a flag, and a timer on the UI thread
drains them. The same applies to quitting: calling ``app.quit()`` from the reader thread
leaves the window on screen forever.

**Where the total comes from.** The shared analysis report carries an exact record count
per candidate. When the record path matches one, the bar has a denominator. When there is
no report, or the path is not in it -- the user typed a path by hand -- the panel shows
counts and no percentage. A guessed denominator produces a bar that fills at the wrong
speed, which is worse than a bar that only counts.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gigaxml.checkpoint import CHECKPOINT_FILENAME, Checkpoint, CheckpointError, read_checkpoint
from gigaxml.config_shape import load_config, parse_config
from gigaxml.errors import ConfigError, GigaXMLError
from gigaxml.gui.run_report import report_path_for
from gigaxml.gui.widgets import (
    ComboBox,
    EmptyState,
    PageHeader,
    PathLineEdit,
    ProgressCurve,
    SectionCard,
    SpinBox,
    StatCard,
    copy_path_button,
    make_button,
)
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.job_history import HistoryEntry
from gigaxml.workbench.progress import Progress, format_eta, fraction_done
from gigaxml.workbench.run_state import RunState, state_of
from gigaxml.workbench.settings import FORMATS, ON_ERROR

#: How often the UI thread drains what the reader thread collected. 50 ms is under the
#: threshold where a person notices a stall, and the work it does is a handful of widget
#: updates. The brief measured an idle Qt timer firing at 78% of its nominal rate at this
#: interval, so nothing here assumes it fires on schedule.
PUMP_INTERVAL_MS = 50

#: Below this panel width the Source and Output cards stack vertically instead of sharing
#: one row, so their path fields stay readable at the 900 px minimum window size.
_STACK_BREAKPOINT = 700

#: The name every temporary config this panel writes begins with. See
#: :func:`_discard_effective_config` for why it is a named constant rather than a literal
#: in one place.
_EFFECTIVE_PREFIX = "gigaxml-gui-"


def _discard_effective_config(path: Path | None) -> bool:
    """Remove a temporary config this panel wrote, and only one of those.

    **The guard is the point.** This runs once per run started and once more when the
    window closes, unattended; a removal that deletes whatever path it is handed is one
    bad argument away from deleting something that was never ours. So it refuses anything
    whose name does not begin with :data:`_EFFECTIVE_PREFIX`, and anything that is not a
    file.

    This is the second place in ``gigaxml.gui`` that guards a removal this way -- the
    sampling module has the first, for its run directories. Two is not yet worth a shared
    helper; a third would be.
    """
    if path is None:
        return False
    target = Path(path)
    if not target.name.startswith(_EFFECTIVE_PREFIX):
        return False
    if not target.is_file():
        return False
    target.unlink(missing_ok=True)
    return True


def format_elapsed_compact(seconds: float) -> str:
    """Elapsed time with a sub-second unit, matching the results panel's precision.

    ``3.2s`` keeps the compact spelling the progress card has always used for seconds,
    while a short run reads ``14 ms`` instead of the misleading ``0.0s``.
    """
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    return f"{seconds:.1f}s"


def _set_field_error(widget: QWidget, error: bool) -> None:
    widget.setProperty("state", "error" if error else "")
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ExecutionPanel(QWidget):
    """Choose an output, run the extraction, watch it, stop it."""

    #: Emitted when the empty state asks to open a document.
    open_document_requested = Signal()

    #: Emitted once when a run ends, whatever the outcome. The window listens so it can
    #: look at the run report and show what went wrong; this panel does not read the report
    #: itself, because saying what a failure means is not this panel's job.
    finished = Signal()

    #: Emitted when a run could not be started at all, with the reason and its kind.
    #:
    #: This is the config that will not load. There is no child process and no run report,
    #: so it never reaches :attr:`finished` -- and it is still a failure the user must be
    #: told about, with the same treatment as any other. The second argument is the
    #: exception's class name, which the window dispatches on: nothing else carries it.
    start_failed = Signal(str, str)

    #: Emitted once the child has been started, so the window can show a running status.
    started = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._process: CliProcess | None = None
        self._received: list[Progress] = []
        self._run_result: RunResult | None = None
        #: ★ **There is no ``_finished`` flag, and its absence is the point.** The run's
        #: state lives on the child it belongs to (:attr:`state`), so it cannot say the run
        #: finished while holding no child, and it cannot be reset by a ``start()`` that
        #: the reader thread is about to contradict. See :mod:`gigaxml.workbench.run_state`.
        self._total: int | None = None
        self._batch_size: int | None = None
        self._probe: CliProcess | None = None
        #: The shared analysis report; the total is read from it, never probed.
        self._report: object | None = None
        #: Whether the user chose the config themselves, so a fields-panel update must not
        #: overwrite it.
        self._config_user_set = False
        #: What the user last chose for ``on_error``, or ``None`` if they have not chosen.
        #: Distinct from the dropdown's current value on purpose -- see `_note_the_override`.
        self._user_on_error: str | None = None
        #: The temporary config the last ``effective_config()`` wrote, if it wrote one.
        self._effective_config: Path | None = None
        #: What the run report looked like when the run in flight was started, or ``None``
        #: when it had not been written. See :meth:`report_was_rewritten`.
        self._report_stamp: tuple[int, int] | None = None
        #: The last progress drawn onto the widgets, and how many have been drawn.
        self._last_progress: Progress | None = None
        self._progress_updates = 0
        #: How many of those updates happened with the child still alive.
        self._progress_while_running = 0
        self._bar_animation: QPropertyAnimation | None = None

        self._build()

        self._pump = QTimer(self)
        self._pump.setInterval(PUMP_INTERVAL_MS)
        self._pump.timeout.connect(self._drain)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("execution_scroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(self._scroll)
        content.setObjectName("execution_content")
        self._scroll.setWidget(content)
        outer.addWidget(self._scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("STEP 05 · EXECUTE"),
            title=tr("Run the extraction."),
            description=tr(
                "Start the CLI in the background and watch progress without blocking the window."
            ),
            accent=tr("extraction"),
        )
        self._start = make_button(tr("Start"), self, kind="primary", icon_name="play")
        self._start.clicked.connect(self.start)
        self._cancel = make_button(tr("Cancel"), self, kind="danger", icon_name="stop")
        self._cancel.clicked.connect(self.cancel)
        self._cancel.setEnabled(False)
        self._header.add_action(self._start)
        self._header.add_action(self._cancel)
        layout.addWidget(self._header)

        self._empty_card = SectionCard(self)
        self._empty = EmptyState(
            self._empty_card,
            icon="execute",
            title=tr("Open a document to run the extractor"),
            description=tr(
                "Open a document on the Document page, or type a source path below. "
                "The extraction runs in the CLI child process."
            ),
            action_text=tr("Open document…"),
            hint=tr("You can also fill in the source and output paths by hand."),
        )
        self._empty.action_clicked.connect(self.open_document_requested.emit)
        self._empty_card.add_widget(self._empty)
        layout.addWidget(self._empty_card)

        self._source_card = SectionCard(self, title=tr("Source"))
        source_form = QFormLayout()
        source_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self._source = PathLineEdit(self._source_card)
        self._source.setPlaceholderText(tr("an .xml or .xml.gz file"))
        self._source.textChanged.connect(self._on_source_edited)
        browse = make_button(tr("Browse…"), self._source_card, kind="secondary", icon_name="folder")
        browse.clicked.connect(self.choose_source)
        self._source_copy = copy_path_button(self._source, self._source_card)
        source_row = QHBoxLayout()
        source_row.setSpacing(4)
        source_row.addWidget(self._source, 1)
        source_row.addWidget(browse)
        source_row.addWidget(self._source_copy)
        source_form.addRow(tr("Input file"), source_row)
        self._source_error = QLabel("", self._source_card)
        self._source_error.setObjectName("execution_error")
        self._source_error.setWordWrap(True)
        self._source_error.setVisible(False)
        source_form.addRow(self._source_error)

        self._config = PathLineEdit(self._source_card)
        self._config.setPlaceholderText(tr("a YAML or JSON config"))
        config_browse = make_button(
            tr("Browse…"), self._source_card, kind="secondary", icon_name="folder"
        )
        config_browse.clicked.connect(self._choose_config)
        self._config_copy = copy_path_button(self._config, self._source_card)
        config_row = QHBoxLayout()
        config_row.setSpacing(4)
        config_row.addWidget(self._config, 1)
        config_row.addWidget(config_browse)
        config_row.addWidget(self._config_copy)
        source_form.addRow(tr("Config"), config_row)
        # Typing a path and leaving the field is the other way a config is chosen, and it has
        # to sync the policy too. ``editingFinished`` rather than ``textChanged``: the latter
        # fires per keystroke, so every prefix of the path would be a load attempt.
        self._config.editingFinished.connect(self._note_user_config)
        self._config.editingFinished.connect(self._sync_on_error_with_config)

        self._record_path = PathLineEdit(self._source_card)
        self._record_path.setPlaceholderText("/catalog/products/product")
        self._record_path.setToolTip(
            tr(
                "Used only to find the total for the progress bar, from the analysis report. "
                "The extraction itself takes the record path from the config."
            )
        )
        self._record_path.textChanged.connect(self._update_total_from_report)
        self._record_copy = copy_path_button(self._record_path, self._source_card)
        record_row = QHBoxLayout()
        record_row.setSpacing(4)
        record_row.addWidget(self._record_path, 1)
        record_row.addWidget(self._record_copy)
        source_form.addRow(tr("Record path (for the total)"), record_row)
        self._source_card.add_layout(source_form)

        self._output_card = SectionCard(self, title=tr("Output"))
        output_form = QFormLayout()
        output_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self._output = PathLineEdit(self._output_card)
        self._output.setPlaceholderText(tr("where to write the rows"))
        self._output.textChanged.connect(self._on_output_edited)
        output_browse = make_button(
            tr("Browse…"), self._output_card, kind="secondary", icon_name="folder"
        )
        output_browse.clicked.connect(self._choose_output)
        self._output_copy = copy_path_button(self._output, self._output_card)
        output_row = QHBoxLayout()
        output_row.setSpacing(4)
        output_row.addWidget(self._output, 1)
        output_row.addWidget(output_browse)
        output_row.addWidget(self._output_copy)
        output_form.addRow(tr("Output"), output_row)
        self._output_error = QLabel("", self._output_card)
        self._output_error.setObjectName("execution_error")
        self._output_error.setWordWrap(True)
        self._output_error.setVisible(False)
        output_form.addRow(self._output_error)

        # Every item carries its value in the item's data, and every read of a choice goes
        # through ``currentData``: the label is translatable, the value is not. These two
        # values are written into a config file and a ``--format`` flag, so a combo whose
        # display had been translated while the reads still used ``currentText`` would hand
        # the CLI Chinese where it required English -- with every widget on screen looking
        # perfectly normal.
        self._format = ComboBox(self._output_card)
        for value in FORMATS:
            self._format.addItem(tr(value), value)
        output_form.addRow(tr("Format"), self._format)

        self._on_error = ComboBox(self._output_card)
        for value in ON_ERROR:
            self._on_error.addItem(tr(value), value)
        self._on_error.setToolTip(
            tr(
                "What to do when one record cannot be extracted. Opening a config sets this to "
                "what that config says; changing it afterwards overrides the config, and the "
                "line underneath says so."
            )
        )
        self._on_error.currentIndexChanged.connect(self._note_the_override)
        output_form.addRow(tr("On error"), self._on_error)

        self._on_error_notice = QLabel("", self._output_card)
        self._on_error_notice.setWordWrap(True)
        self._on_error_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._on_error_notice.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._on_error_notice.setMinimumWidth(1)
        # Hidden from the start, not merely empty: a widget nobody has hidden is "visible",
        # so an empty one would read as a notice that says nothing.
        self._on_error_notice.setVisible(False)
        output_form.addRow(self._on_error_notice)

        self._checkpoint = SpinBox(self._output_card)
        self._checkpoint.setRange(0, 100_000_000)
        self._checkpoint.setSpecialValueText(tr("off"))
        self._checkpoint.setValue(0)
        self._checkpoint.setToolTip(
            tr(
                "Commit the output in parts of this many records, so an interrupted run can "
                "be continued. Off writes a single file."
            )
        )
        output_form.addRow(tr("Checkpoint every"), self._checkpoint)

        self._resume = QCheckBox(tr("Resume the run already in that directory"), self._output_card)
        self._resume.setToolTip(
            tr(
                "Continue the run a checkpoint was made from. The tool refuses if the source "
                "or the config has changed since, and says exactly what differs. Never turned "
                "on for you: resuming is a decision, not a default."
            )
        )
        self._resume.setEnabled(False)
        output_form.addRow(self._resume)

        self._resume_notice = QLabel("", self._output_card)
        self._resume_notice.setWordWrap(True)
        self._resume_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._resume_notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._resume_notice.setMinimumWidth(1)
        self._resume_notice.setVisible(False)
        output_form.addRow(self._resume_notice)
        self._output_card.add_layout(output_form)

        settings_row = QHBoxLayout()
        settings_row.setSpacing(20)
        settings_row.setAlignment(Qt.AlignmentFlag.AlignTop)
        settings_row.addWidget(self._source_card, 1)
        settings_row.addWidget(self._output_card, 1)
        self._settings_layout = settings_row
        layout.addLayout(settings_row)

        # The two things that decide whether there is anything to resume: which directory,
        # and whether checkpointing is on at all.
        self._output.editingFinished.connect(self._note_resumable)
        self._checkpoint.valueChanged.connect(self._note_resumable)

        self._progress_card = SectionCard(self, title=tr("Progress"))
        top_row = QHBoxLayout()
        self._percent = QLabel("—", self._progress_card)
        self._percent.setObjectName("progress_percent")
        top_row.addWidget(self._percent)
        top_row.addStretch(1)
        self._status_pill = QLabel(tr("not started"), self._progress_card)
        self._status_pill.setObjectName("status_pill")
        self._status_pill.setProperty("state", "idle")
        top_row.addWidget(self._status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        self._progress_card.add_layout(top_row)

        self._bar = QProgressBar(self._progress_card)
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._progress_card.add_widget(self._bar)

        self._counts = QLabel(tr("not started"), self._progress_card)
        self._counts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # A failure puts the CLI's own message here, and those are full of Windows paths --
        # no spaces, so wrapping alone does not help and the label's width hint grew until
        # the window was 4340 pixels wide. Ignored means the layout decides the width.
        self._counts.setWordWrap(True)
        self._counts.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._counts.setMinimumWidth(1)
        self._progress_card.add_widget(self._counts)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self._stat_records = StatCard(
            self._progress_card, label=tr("Records"), value="0", description=tr("read")
        )
        self._stat_rows = StatCard(
            self._progress_card, label=tr("Rows"), value="0", description=tr("written")
        )
        self._stat_rejected = StatCard(
            self._progress_card, label=tr("Rejected"), value="0", description=tr("quarantined")
        )
        self._stat_elapsed = StatCard(
            self._progress_card, label=tr("Elapsed"), value="0 ms", description=tr("elapsed")
        )
        for card in (
            self._stat_records,
            self._stat_rows,
            self._stat_rejected,
            self._stat_elapsed,
        ):
            stats_row.addWidget(card, 1)
        self._progress_card.add_layout(stats_row)

        self._curve = ProgressCurve(self._progress_card)
        self._progress_card.add_widget(self._curve)

        self._log = QPlainTextEdit(self._progress_card)
        self._log.setObjectName("execution_log")
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(200)
        self._log.setMinimumHeight(80)
        self._log.setMaximumHeight(140)
        self._log.setPlaceholderText(tr("Progress log"))
        self._progress_card.add_widget(self._log)

        layout.addWidget(self._progress_card)
        layout.addStretch(1)
        self._sync_empty_state()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def _apply_responsive_layout(self) -> None:
        """Stack the Source and Output cards when the window is too narrow.

        Side by side, the minimum 900 px window left each path field ~90 px wide and
        cut its placeholder and path down to a few characters. Stacked, each card gets
        the full content width; the page already scrolls vertically.
        """
        direction = (
            QBoxLayout.Direction.TopToBottom
            if self.width() < _STACK_BREAKPOINT
            else QBoxLayout.Direction.LeftToRight
        )
        if self._settings_layout.direction() != direction:
            self._settings_layout.setDirection(direction)
            self._settings_layout.invalidate()

    def _sync_empty_state(self) -> None:
        if not hasattr(self, "_empty_card"):
            return
        empty = not self._source.text().strip()
        self._empty_card.setVisible(empty)

    def _on_source_edited(self) -> None:
        self._sync_empty_state()
        self._clear_field_error(self._source, self._source_error)

    def _on_output_edited(self) -> None:
        self._clear_field_error(self._output, self._output_error)

    @staticmethod
    def _clear_field_error(field: QWidget, label: QLabel) -> None:
        label.setText("")
        label.setVisible(False)
        _set_field_error(field, False)

    def _show_field_errors(self, source_missing: bool, output_missing: bool) -> None:
        if source_missing:
            self._source_error.setText(tr("Choose an input file first."))
            self._source_error.setVisible(True)
            _set_field_error(self._source, True)
        else:
            self._clear_field_error(self._source, self._source_error)
        if output_missing:
            self._output_error.setText(tr("Choose an output directory first."))
            self._output_error.setVisible(True)
            _set_field_error(self._output, True)
        else:
            self._clear_field_error(self._output, self._output_error)
        target = self._source if source_missing else self._output
        target.setFocus()
        self._scroll.ensureWidgetVisible(self._source_card if source_missing else self._output_card)

    def empty_state(self) -> EmptyState:
        return self._empty

    def scroll_to_top(self) -> None:
        self._scroll.verticalScrollBar().setValue(0)

    def effective_config(self) -> Path:
        """The config to run with, with the panel's ``on_error`` choice applied.

        ``on_error`` is a config key rather than a command-line flag, so honouring the
        dropdown means producing a config. That is done by reading the user's file into a
        mapping, changing the one key, and handing it to the project's own
        :func:`~gigaxml.config.parse_config` -- which is the same validation the CLI runs,
        so a config this panel accepts is a config the CLI accepts.

        When the choice already matches the file, the file is passed through untouched:
        an override that rewrites the user's config for no reason is a way to lose the
        comments and the formatting they wrote it with.

        Raises:
            ConfigError: the config is missing or invalid. The caller shows the message,
                which comes from the project's loader and says what and where.
        """
        original = self._config.text().strip()
        if not original:
            raise ConfigError("no config chosen")
        path = Path(original)
        # The value, never the label: this string goes into a config file, and the label
        # is the part that translation is allowed to change.
        wanted = self._on_error.currentData()

        loaded = load_config(path)
        if loaded.on_error.value == wanted:
            return path

        raw = _read_mapping(path)
        raw["on_error"] = wanted
        # Validated by the project, not by this panel. If the override produced something
        # the CLI would reject, that is a bug here and it should fail here.
        parse_config(raw, source=str(path))

        # One at a time. Each call replaces the last, and the panel removes the last when
        # it closes -- so a session that starts a hundred runs leaves nothing behind.
        _discard_effective_config(self._effective_config)
        handle, name = tempfile.mkstemp(prefix=_EFFECTIVE_PREFIX, suffix=".json", text=True)
        with open(handle, "w", encoding="utf-8") as stream:  # noqa: PTH123
            json.dump(raw, stream, indent=2)
        self._effective_config = Path(name)
        return self._effective_config

    def shutdown(self) -> None:
        """Give up whatever is not the user's to clean up.

        Called by the window when it closes, because Qt does not deliver ``closeEvent`` to
        a child widget -- closing the window hides and destroys the panels, it does not
        close them -- and a temporary config left behind is exactly the sort of thing that
        accumulates silently.

        **And the child and the pump, which this used to leave running.** The other two
        panels were given the same treatment in the round that found this, and this one was
        missed -- so a window closed mid-run left its child reading pipes, its pump firing
        at a window nobody was looking at, and the child's two reader threads alive. Those
        are the threads the CI segfault's traceback shows still in their loops while the
        main thread collects garbage.
        """
        # Idempotent: the window closes this panel and a test may also close the
        # panel itself, and both routes land here. Without this, anything that
        # destroys the C++ objects (deleteLater, say) runs twice, and the second
        # pass touches what the first one freed.
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        process = self._process
        self._process = None
        if process is not None:
            process.kill()
        # **The probe too.** This panel starts a second child -- `inspect <source> --json` --
        # to count the records for the progress bar, and it was the one thing shutdown()
        # did not touch. A window closed while it was in flight left that child reading
        # pipes, and its on_finished callback reaches for widgets that are on their way out.
        probe = self._probe
        self._probe = None
        if probe is not None:
            probe.kill()
        self._pump.stop()
        if self._bar_animation is not None:
            self._bar_animation.stop()
            self._bar_animation = None
        _discard_effective_config(self._effective_config)
        self._effective_config = None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        """Also correct when the panel itself is closed, as a test may do."""
        self.shutdown()
        super().closeEvent(event)

    # -- file pickers ------------------------------------------------------

    def choose_source(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("Choose a document"), "", tr("XML documents (*.xml *.xml.gz);;All files (*)")
        )
        if chosen:
            self.set_source(chosen)

    def _choose_config(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("Choose a config"), "", tr("Configs (*.yaml *.yml *.json);;All files (*)")
        )
        if chosen:
            self.set_config(chosen)

    def _choose_output(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("Where to write"), "", "CSV (*.csv);;JSON Lines (*.jsonl);;Parquet (*.parquet)"
        )
        if chosen:
            self._output.setText(chosen)

    # -- the total ---------------------------------------------------------

    def set_source(self, path: str | Path | None) -> None:
        """Point the panel at a document, clearing a report that belonged to another one."""
        text = "" if path is None else str(path)
        self._source.setText(text)
        report = self._report
        if report is not None and str(getattr(report, "source", "")) != text:
            self._report = None
        self._update_total_from_report()

    def set_report(self, report: object | None) -> None:
        """Take the shared analysis report; the total is read from it, never probed."""
        self._report = report
        if report is not None and not self._record_path.text().strip():
            candidates = getattr(report, "candidates", ())
            if candidates:
                self._record_path.setText(candidates[0].path)
        self._update_total_from_report()

    def set_record_path(self, path: str | None) -> None:
        """Set the record path whose count drives the bar."""
        self._record_path.setText(path or "")

    def _update_total_from_report(self) -> None:
        """Recompute the denominator from the shared report, or leave it unknown."""
        report = self._report
        record_path = self._record_path.text().strip()
        total: int | None = None
        if report is not None and record_path:
            for candidate in getattr(report, "candidates", ()):
                if getattr(candidate, "path", None) == record_path:
                    count = getattr(candidate, "count", None)
                    if isinstance(count, int) and not isinstance(count, bool):
                        total = count
                    break
        self._total = total

    def _probe_total(self) -> None:
        """Recompute the total from the shared report.

        Kept as the method the window and older tests call; it no longer starts an
        ``inspect`` child. Without a report the total stays unknown (indeterminate).
        """
        self._update_total_from_report()

    def total(self) -> int | None:
        """The denominator for the bar, or ``None`` when it is not known."""
        return self._total

    # -- running -----------------------------------------------------------

    def build_args(self) -> list[str]:
        """The CLI arguments this panel's controls describe.

        Public and separate from :meth:`start` so that the argument mapping can be
        tested without starting a process.
        """
        args = [
            "extract",
            self._source.text().strip(),
            "-c",
            str(self.effective_config()),
            "-o",
            self._output.text().strip(),
            "--format",
            # The value, not the label: this is a CLI argument, and a translated label
            # would hand the CLI a language it refuses.
            self._format.currentData(),
            "--progress",
        ]
        if self._batch_size is not None:
            args += ["--batch-size", str(self._batch_size)]
        every = self._checkpoint.value()
        if every > 0:
            args += ["--checkpoint-every", str(every)]
        # Only when the user ticked it. A resumed run and a fresh one are different runs,
        # and quietly continuing somebody's earlier work is not something to do for them.
        if every > 0 and self._resume.isChecked():
            args.append("--resume")
        return args

    def apply_defaults(
        self,
        *,
        output_format: str,
        on_error: str,
        batch_size: int,
    ) -> None:
        """Take the stored preferences into the controls that use them.

        ⑨ says a preference has to reach the run, not just the file. This is how: the two
        combo boxes are set, and the batch size is kept for :meth:`build_args`.

        An unknown value is ignored rather than raised -- a preference file is a cache of
        choices, and refusing to open because one went stale helps nobody.
        """
        index = self._format.findData(output_format)
        if index >= 0:
            self._format.setCurrentIndex(index)
        # Through the helper, and deliberately **not** recorded as the user's choice: a
        # stored preference is the program handing a value back, and the notice must not
        # claim the user picked it.
        self._set_on_error_index(on_error)
        self._batch_size = batch_size

    def set_defaults_source(self, batch_size: int) -> None:
        """Set just the batch size. Kept separate so a caller need not know the rest."""
        self._batch_size = batch_size

    def snapshot_state(self) -> dict[str, object]:
        """The controls' values, for a window rebuilt in another language."""
        return {
            "source": self._source.text(),
            "config": self._config.text(),
            "config_user_set": self._config_user_set,
            "output": self._output.text(),
            "format": self._format.currentData(),
            "on_error": self._on_error.currentData(),
            "user_on_error": self._user_on_error,
            "batch_size": self._batch_size,
            "checkpoint_every": self._checkpoint.value(),
            "resume": self._resume.isChecked(),
            "record_path": self._record_path.text(),
        }

    def restore_state(self, state: dict[str, object]) -> None:
        """Put back a state taken by :meth:`snapshot_state` (language switch)."""
        source = state.get("source")
        if isinstance(source, str):
            self.set_source(source or None)
        record_path = state.get("record_path")
        if isinstance(record_path, str):
            self.set_record_path(record_path)
        config = state.get("config")
        if isinstance(config, str) and config:
            if state.get("config_user_set"):
                self.set_config(config)
            else:
                self._config.setText(config)
        on_error = state.get("on_error")
        if isinstance(on_error, str):
            self._set_on_error_index(on_error)
        user_on_error = state.get("user_on_error")
        self._user_on_error = user_on_error if isinstance(user_on_error, str) else None
        output = state.get("output")
        if isinstance(output, str):
            self._output.setText(output)
        fmt = state.get("format")
        if isinstance(fmt, str):
            index = self._format.findData(fmt)
            if index >= 0:
                self._format.setCurrentIndex(index)
        batch_size = state.get("batch_size")
        if isinstance(batch_size, int) and not isinstance(batch_size, bool):
            self._batch_size = batch_size
        every = state.get("checkpoint_every")
        if isinstance(every, int) and not isinstance(every, bool):
            self._checkpoint.setValue(every)
        resume = state.get("resume")
        if isinstance(resume, bool):
            self._resume.setChecked(resume)
        self._note_resumable()
        self._note_the_override()

    def start(self) -> None:
        """Launch the extraction. Returns as soon as the child is started."""
        if self._process is not None and self._process.is_running:
            return
        source_missing = not self._source.text().strip()
        output_missing = not self._output.text().strip()
        if source_missing or output_missing:
            self._show_field_errors(source_missing, output_missing)
            self._counts.setText(tr("choose an input and an output first"))
            return
        self._clear_field_error(self._source, self._source_error)
        self._clear_field_error(self._output, self._output_error)
        try:
            args = self.build_args()
        except GigaXMLError as exc:
            # **``GigaXMLError``, not ``ConfigError``.** The loader raises more than one
            # kind and they do not share that parent: an undeclared namespace prefix raises
            # ``FieldPathError``, a *sibling* of ``ConfigError``, so catching only the
            # latter let it escape from a button press into the event loop. The project's
            # own loader produced it, so it already says what is wrong and where.
            self._counts.setText(tr("config error: {}").format(exc))
            # And said again where the user can act on it. The panel that owns the run is
            # not the place to explain a config -- there is no run to explain.
            self.start_failed.emit(str(exc), type(exc).__name__)
            return

        self._received = []
        self._run_result = None
        self._last_progress = None
        self._progress_updates = 0
        self._progress_while_running = 0
        # Taken here, after the early returns, because a run that never started has no
        # report to attribute. See `report_was_rewritten` for what this is for.
        self._report_stamp = self._report_identity()
        self._reset_progress()
        self._bar.setRange(0, 100)
        self._counts.setText(tr("starting…"))
        self._set_status_pill(tr("starting…"), "running")
        self._start.setEnabled(False)
        self._cancel.setEnabled(True)

        process = CliProcess(
            args,
            on_progress=self._received.append,  # reader thread: append only
            on_finished=self._note_finished,  # reader thread: record the result only
        )
        self._process = process
        process.start()
        self._pump.start()
        self.started.emit()

    def _note_finished(self, run: RunResult) -> None:
        """Runs on the reader thread. Records the outcome and nothing else.

        Not even ``app.quit()``. Doing that from here leaves the window on screen with
        no event loop to close it -- a hang that looks like the application ignoring you.

        **And no flag, which is the change.** The reader thread used to end with
        ``self._finished = True``, and the UI thread's pump used to read it -- two
        threads agreeing on a boolean that either could write. The state is set by
        :class:`~gigaxml.workbench.cli_process.CliProcess` itself, before this callback runs, so
        by the time this line executes the run already knows how it ended and the panel has
        only to hold on to the details.
        """
        self._run_result = run

    @property
    def state(self) -> RunState:
        """Where this panel's run is, as one value.

        **Read from the child rather than kept here, and that is the whole change.** A
        panel-local copy would be a second answer to a question the child can already
        answer, and the two would drift the moment a run ended without the panel being
        told -- which is precisely the failure that made the old ``_finished`` flag worth
        removing. :func:`~gigaxml.workbench.run_state.state_of` supplies
        :attr:`~gigaxml.workbench.run_state.RunState.IDLE` for a panel holding no child, which
        includes one that has been shut down.
        """
        return state_of(self._process)

    def cancel(self) -> None:
        """Stop the child and wait for it to actually be gone."""
        if self._process is None:
            return
        self._cancel.setEnabled(False)
        self._counts.setText(tr("cancelling…"))
        self._process.kill()

    def is_running(self) -> bool:
        return self._process is not None and self._process.is_running

    def run_result(self) -> RunResult | None:
        return self._run_result

    # -- reading back, for the window --------------------------------------

    def output_path(self) -> Path:
        """Where the output goes, as typed. The run report lands beside it."""
        return Path(self._output.text().strip())

    def is_checkpointing(self) -> bool:
        """Whether this run writes parts into a directory instead of one file.

        The report's location depends on it: ``--output`` names the parts directory in that
        mode, so the summary goes inside rather than beside.
        """
        return self._checkpoint.value() > 0

    def _report_identity(self) -> tuple[int, int] | None:
        """``(mtime_ns, size)`` of the run report, or ``None`` when there is not one yet.

        Both halves, because either alone is a weak fingerprint: a report rewritten within
        the same clock tick keeps its size in the common case, and a rewritten report that
        happens to be the same length would be indistinguishable on mtime alone at a coarse
        resolution. Together they are what says a file was *touched*, which is the question
        being asked.
        """
        report = report_path_for(self.output_path(), checkpointing=self.is_checkpointing())
        try:
            stat = report.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def last_progress(self) -> Progress | None:
        """The last progress line the window was told, or ``None`` if none has arrived.

        Exposed because "the progress bar moved" is otherwise not checkable: ``_received``
        is drained and cleared on every pass, and the widgets are reached only by walking
        Qt's object tree. A bar that jumps from zero to full when the work is already done
        satisfies every other reading of "it shows progress", so the one that matters --
        that it moved *during* the run -- needs a value a test can ask for.
        """
        return self._last_progress

    def progress_updates(self) -> int:
        """How many progress lines have been drawn onto the widgets this session.

        Not the number of lines the CLI emitted: only what reached a widget counts, because
        the gap between the two is exactly where a run would appear to have hung.
        """
        return self._progress_updates

    def progress_while_running(self) -> int:
        """How many of those updates happened **while the child was still running**.

        **This is the number that answers "does the bar move during the wait?", and it is
        strictly more than :meth:`progress_updates` can tell you.** The CLI always writes a
        closing progress line on the way out, so a run that never moved the bar until it
        finished still produces one update -- indistinguishable, by count alone, from a run
        that reported progress throughout. The difference is *when*, and that is the only
        thing this panel can read: a progress bar that fills at the moment the work is
        already done tells a person waiting on a large file nothing at all.

        Counted inside :meth:`_show`, where the child's exit status is read at the same
        moment the widgets are set. A caller cannot reconstruct it by polling, because
        polling answers for *now* rather than for the instant of the update -- which is how
        the first version of that test passed locally and failed on every CI platform.
        """
        return self._progress_while_running

    def report_was_rewritten(self) -> bool:
        """Whether the run that just finished wrote the report sitting beside the output.

        **``True`` is the common case and ``False`` is the one that used to be mishandled.**
        The CLI writes its summary on the way out, so any run that reached the end replaced
        whatever was there. But a run refused before it starts — ``validate_resume`` on a
        source that has changed, a second run over a directory that already holds a
        checkpoint — exits without writing anything, and what is on disk then belongs to an
        *earlier* run.

        Reading it anyway is how a window ends up explaining one failure with another's
        words. Measured, through the panel: a checkpointed run that failed on a bad value,
        then a resume against a source that had since changed, reported the **first** run's
        ``FieldTypeError`` — while the child had printed ``cannot resume`` with both source
        hashes on stderr, in as many words, immediately before.
        """
        return self._report_stamp != self._report_identity()

    # -- resuming ----------------------------------------------------------

    def set_resume(self, resume: bool) -> None:
        """Tick or untick Resume, as if the user had."""
        self._resume.setChecked(resume)

    def is_resuming(self) -> bool:
        return self._resume.isChecked()

    def resume_notice_text(self) -> str:
        return self._resume_notice.text()

    def is_resume_offered(self) -> bool:
        """Whether the panel is telling the user there is something to resume.

        ``isHidden`` rather than ``isVisible``: the panel has to be readable without a
        window on screen.
        """
        return not self._resume_notice.isHidden()

    def unfinished_run_here(self) -> Checkpoint | None:
        """The manifest of an unfinished run in this output directory, if there is one.

        Read with the project's own reader rather than by parsing JSON here: the manifest
        has a format version and a set of required keys, and a second reader would be a
        second answer to what a valid one is.
        """
        if not self.is_checkpointing():
            return None
        directory = self._output.text().strip()
        if not directory:
            return None
        try:
            checkpoint = read_checkpoint(Path(directory) / CHECKPOINT_FILENAME)
        except CheckpointError:
            # Missing, unreadable, or a format this build does not know. None of those is
            # something to offer a resume from, and none of them is worth complaining about
            # here -- pressing Start says what is wrong with the directory.
            return None
        return None if checkpoint.complete else checkpoint

    def apply_history_entry(self, entry: HistoryEntry, *, config: Path | None) -> str | None:
        """Fill the controls from a row of the history, or say why it cannot be done.

        **Returns ``None`` when the panel is ready, and a sentence when it is not.** The
        reasons are the ones a user can act on, and none of them is worked around:

        * not a resumable run — this one finished, or never checkpointed, so there is
          nothing to continue;
        * no config remembered — ``--config`` is required by the CLI, and the report records
          a *fingerprint* of the parsed config rather than the path it was read from, so the
          path has to have been remembered when the run happened. It is not guessed: a
          config chosen by resemblance is a run that is not the run being continued;
        * the config file is gone — remembered, and no longer there.

        **Nothing here checks that the source or the config still matches the checkpoint.**
        That is ``validate_resume``'s job and it is better at it: it hashes both sides and
        prints what differs. A panel that pre-checked would either duplicate that or make a
        promise it cannot keep, and the refusal already arrives with its own advice — see
        ``test_gui_resume.py::test_a_changed_source_is_shown_with_both_values``.

        The part size is recovered from the report's list of parts rather than remembered
        separately, for the reason :class:`gigaxml.workbench.job_history.HistoryEntry` gives.
        """
        if not entry.can_resume:
            return tr("That run did not stop partway, so there is nothing to continue.")
        if config is None:
            return tr(
                "The config that run used is not remembered, and the report records a "
                "fingerprint rather than a path. Choose a config here to continue it."
            )
        if not config.is_file():
            return tr("The config that run used, {}, is no longer there.").format(config)
        if entry.source is None:
            return tr("That report does not say which document it read.")

        output = entry.checkpoint_directory or entry.output
        if output is None:
            return tr("That report does not say where its parts are.")

        self._source.setText(str(entry.source))
        self._config_user_set = True
        self._config.setText(str(config))
        self._output.setText(str(output))
        if entry.checkpoint_every is not None:
            self._checkpoint.setValue(entry.checkpoint_every)
        if entry.output_format is not None:
            index = self._format.findData(entry.output_format)
            if index >= 0:
                self._format.setCurrentIndex(index)
        # Ticked, and then the notice is recomputed rather than assumed: whether the parts on
        # disk are still intact is the manifest's answer, and the notice is what says so.
        self._resume.setChecked(True)
        self._note_resumable()
        return None

    def _note_resumable(self) -> None:
        """Say there is an unfinished run here, and how far it got.

        The counts come from the manifest, which is written as each part is committed --
        they are what the tool recorded, not a guess about a directory that is by
        definition not a finished run.
        """
        self._resume.setEnabled(self.is_checkpointing())
        if not self.is_checkpointing():
            self._resume.setChecked(False)
        unfinished = self.unfinished_run_here()
        if unfinished is None:
            self._resume_notice.setText("")
            self._resume_notice.setVisible(False)
            return
        parts = len(unfinished.parts)
        noun = tr("part") if parts == 1 else tr("parts")
        self._resume_notice.setText(
            tr(
                "There is an unfinished run in this directory: {} {}, {} rows, {} records "
                "consumed. Tick Resume to continue it, or choose another directory."
            ).format(f"{parts:,}", noun, f"{unfinished.rows:,}", f"{unfinished.records_consumed:,}")
        )
        self._resume_notice.setVisible(True)

    def _set_on_error_index(self, policy: str) -> bool:
        """Point the dropdown at ``policy`` and re-derive the notice. Returns whether it moved.

        **All three places that move this dropdown go through here**, and the reason is a
        Qt trap this project has now hit twice. ``currentIndexChanged`` fires only when the
        index actually *changes*, so ``setCurrentIndex(0)`` on a combo already sitting at 0
        does nothing at all -- and with it, the notice that hangs off that signal keeps
        saying whatever it last said. Measured: the user sets the dropdown back to the
        config's value, all three values now agree, and the notice still claimed the choice
        had been replaced, naming the value the user had just agreed to.

        So the notice is re-derived here explicitly rather than left to the signal. A policy
        this combo does not offer is ignored, as everywhere else.
        """
        index = self._on_error.findData(policy)
        if index < 0:
            return False
        self._on_error.setCurrentIndex(index)
        # Deliberately unconditional, including when the index did not move: the notice
        # depends on more than the index, and the whole point is that it can be stale while
        # the index is steady.
        self._note_the_override()
        return True

    def set_on_error(self, policy: str) -> None:
        """Choose the on-error policy, as if the user had picked it.

        Here so the error panel's advice can be acted on rather than only read: pressing
        "set on_error to quarantine" has to arrive at the same state as choosing it from
        the list. A policy this panel does not offer is ignored rather than added -- the
        list is the set of things the CLI accepts here, and inventing an entry would put
        something in front of the user that the run would then reject.
        """
        index = self._on_error.findData(policy)
        if index < 0:
            return
        # Recorded, not just applied. This is what lets `_note_the_override` say "your
        # choice was replaced" rather than only noticing when the two *current* values
        # disagree -- which, after a config has already overwritten the dropdown, they
        # never do. See `_user_on_error`.
        self._user_on_error = policy
        # Through the helper, which re-derives the notice. Left to the signal this would be
        # missed whenever the value did not change, leaving a notice that says a choice was
        # replaced when the user had just agreed to it. See `_set_on_error_index`.
        self._set_on_error_index(policy)

    # -- following the config's policy -------------------------------------

    def _note_user_config(self) -> None:
        if self._config.text().strip():
            self._config_user_set = True

    def follow_config(self, path: str | Path | None) -> None:
        """Follow the config generated by the fields panel unless the user chose one."""
        if path is None:
            return
        if self._config_user_set and self._config.text().strip():
            return
        self._config.setText(str(path))

    def set_config(self, path: str | Path) -> None:
        """Choose a config file, and follow the ``on_error`` it asks for.

        **The panel starts out agreeing with the file.** A dropdown reading ``abort`` while
        the file says ``quarantine`` is the panel quietly rewriting the user's config: the
        run does what the dropdown says, and nothing tells them it did. Opening the file
        sets the dropdown to what the file says, so a disagreement can only come from
        someone changing the dropdown afterwards -- which is deliberate, and which the line
        under it then states with both values.
        """
        self._config_user_set = True
        self._config.setText(str(path))
        self._sync_on_error_with_config()

    def _sync_on_error_with_config(self) -> None:
        """Take the policy from the config, if there is one to take.

        **Deliberately not :meth:`set_on_error`.** That method records the value as the
        user's own choice, because it is also the way the error panel's advice arrives. A
        policy arriving from a file is the opposite: it is the file talking, and recording it
        as the user's choice would erase the very thing the notice needs to report. The
        dropdown is therefore moved through :meth:`_set_on_error_index`, which leaves
        ``_user_on_error`` alone and re-derives the notice.

        The final ``_note_the_override()`` is outside the ``if`` on purpose: **clearing the
        config field also has to re-derive it.** A file that cannot be read asks for
        nothing, and the dropdown does not move -- but the notice attached to it may still be
        describing that file. That is the case where the panel used to keep saying "this
        config sets..." after the config was gone.
        """
        asked = self._configs_on_error()
        if asked is not None:
            self._set_on_error_index(asked)
        else:
            self._note_the_override()

    def _configs_on_error(self) -> str | None:
        """The ``on_error`` the chosen config asks for, or ``None`` if it cannot be read.

        **Nothing is raised and nothing is said.** :meth:`start` already reports an
        unreadable config with the loader's own message, and a second complaint from a
        widget that is only trying to be helpful would be noise on top of it.
        """
        path = self._config.text().strip()
        if not path:
            return None
        try:
            return load_config(Path(path)).on_error.value
        except (GigaXMLError, OSError):
            return None

    def _note_the_override(self) -> None:
        """Say which policy the run will actually use, whenever that is not obvious.

        **One rule governs every branch below: the notice may only assert what is
        certainly true.** That sounds like a style preference and is not -- it is the whole
        fix. An earlier version of this method reported "this config sets on_error to X,
        replacing your choice of Y" whenever the remembered choice differed from the
        dropdown, **without checking whether a config was even open**. Measured, with the
        config field cleared: the panel still said "this config sets...", about a config that
        no longer existed. A user reading that goes looking for a file to go and fix.

        So the notice names the *cause* only when there is a cause to name, and otherwise
        states the effect, which stays true either way.

        Three situations, and they are genuinely different:

        1. **The dropdown disagrees with the file.** The run will use the dropdown's value.
            Both values are on screen, so this needs no explanation beyond naming them.
        2. **A config changed the dropdown away from the user's choice.** The run will use
            the file's value, and the user's own choice is what got dropped. Saying only
            "the run will use abort" would be true and useless -- the dropdown already says
            abort. What the user cannot see is that *they* had said something else.
        3. **The dropdown differs from the remembered choice and no config explains it.**
            Something else moved it -- the settings panel, a saved preference. The config is
            not the story here and must not be named as if it were.

        Silent when nothing is in dispute, which is the ordinary case and the one that has
        to stay quiet: a notice on every run is a notice nobody reads.
        """
        asked = self._configs_on_error()
        effective = self._on_error.currentData()
        chosen = self._user_on_error

        if asked is not None and asked != effective:
            # (1) The dropdown wins over the file, and the user can see both values.
            self._on_error_notice.setText(
                tr("the run will use {}, overriding the config's {}").format(effective, asked)
            )
            self._on_error_notice.setVisible(True)
            return

        if chosen is not None and chosen != effective:
            if asked is not None:
                # (2) The file won, and the user's own choice is what got dropped.
                self._on_error_notice.setText(
                    tr("this config sets on_error to {}, replacing your choice of {}").format(
                        effective, chosen
                    )
                )
            else:
                # (3) No config is open, so nothing here can be blamed on one. The wording
                # is deliberately about the effect and the earlier choice, and says nothing
                # about where the current value came from -- because we do not know.
                self._on_error_notice.setText(
                    tr("the run will use {}, not your earlier choice of {}").format(
                        effective, chosen
                    )
                )
            self._on_error_notice.setVisible(True)
            return

        self._on_error_notice.setText("")
        self._on_error_notice.setVisible(False)

    def on_error_notice_text(self) -> str:
        return self._on_error_notice.text()

    def current_on_error(self) -> str:
        """The policy the next run will use. What the dropdown currently holds."""
        # ``currentData``, not ``currentText``: this is the value a config will receive, and
        # the label above it is the part translation is allowed to rewrite.
        return self._on_error.currentData()

    def user_on_error(self) -> str | None:
        """What the user last chose, or ``None`` if they have not chosen one.

        Separate from :meth:`current_on_error` because the two genuinely differ: opening a
        config moves the first without touching the second, and that gap is the whole of
        8A-9. Exposed so a test can assert on the remembered choice rather than on the
        dropdown it used to be read from.
        """
        return self._user_on_error

    def is_override_noted(self) -> bool:
        """Whether the notice is showing. ``isHidden`` rather than ``isVisible``: the panel
        has to be readable without a window on screen."""
        return not self._on_error_notice.isHidden()

    # -- the UI-thread pump ------------------------------------------------

    def _drain(self) -> None:
        """Move what the reader thread collected onto the widgets. UI thread only."""
        if self._received:
            latest = self._received[-1]
            # Cleared, not trimmed: `del self._received[:-1]` keeps the last element,
            # which leaves one stale entry behind for the next pass to read again.
            self._received.clear()
            self._show(latest)
        # ★ **The pump's old "did it finish" question, now asked of the state.** Reading a
        # flag the reader thread set is what let the panel and the child disagree; asking
        # the child is one question with one answer, and ``is_terminal`` is a property of
        # the enum rather than a second piece of bookkeeping.
        if self.state.is_terminal:
            self._pump.stop()
            self._finish()
            # After _finish, so whoever listens can read the widgets this panel just
            # settled -- and always, not only on failure: the listener decides whether
            # there is anything to say, and a panel that only spoke on failure would have
            # to duplicate that decision.
            self.finished.emit()

    def _set_status_pill(self, text: str, state: str) -> None:
        self._status_pill.setText(text)
        self._status_pill.setProperty("state", state)
        self._status_pill.style().unpolish(self._status_pill)
        self._status_pill.style().polish(self._status_pill)

    def _animate_bar(self, target: int) -> None:
        if self._bar.maximum() == 0:
            return
        if self._bar_animation is not None:
            self._bar_animation.stop()
        if self._bar.value() == target:
            self._bar.setValue(target)
            return
        animation = QPropertyAnimation(self._bar, b"value", self)
        animation.setDuration(300)
        animation.setStartValue(self._bar.value())
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._bar_animation = animation
        animation.start()

    def _reset_progress(self) -> None:
        if self._bar_animation is not None:
            self._bar_animation.stop()
            self._bar_animation = None
        self._bar.setValue(0)
        self._percent.setText("—")
        self._set_status_pill(tr("not started"), "idle")
        self._stat_records.set_value("0")
        self._stat_records.set_description(tr("read"))
        self._stat_rows.set_value("0")
        self._stat_rejected.set_value("0")
        self._stat_elapsed.set_value(format_elapsed_compact(0.0))
        self._curve.clear()
        self._log.clear()

    def _show(self, progress: Progress) -> None:
        # **Recorded here, inside the call that draws the bar, and not by anything outside.**
        # "The bar moved" and "the run was still going" are one statement only at this point;
        # a caller that polls for the first and then checks the second observes two
        # different moments, and on a fast machine the run is over in between -- which is
        # why the first test for this was green here and red on all three CI platforms.
        # `is_running()` reads the child's exit status; see `progress_while_running`.
        if self.is_running():
            self._progress_while_running += 1
        self._last_progress = progress
        self._progress_updates += 1
        if self._progress_updates == 1:
            self._scroll.ensureWidgetVisible(self._progress_card)
        fraction = fraction_done(progress.records, self._total)
        if fraction is None:
            # No denominator, so no bar. A bar that fills at a guessed speed is a lie
            # told with a widget, and the counts beside it are honest on their own.
            self._bar.setRange(0, 0)
            self._percent.setText("—")
            self._curve.add_value(float(progress.records))
        else:
            self._bar.setRange(0, 100)
            self._animate_bar(int(fraction * 100))
            self._percent.setText(f"{int(fraction * 100)}%")
            self._curve.add_value(fraction)
        self._set_status_pill(tr("running"), "running")
        self._stat_records.set_value(f"{progress.records:,}")
        self._stat_records.set_description(
            tr("of {}").format(f"{self._total:,}") if self._total is not None else tr("read")
        )
        self._stat_rows.set_value(f"{progress.rows:,}")
        self._stat_rejected.set_value(f"{progress.rejected:,}")
        self._stat_elapsed.set_value(format_elapsed_compact(progress.elapsed_seconds))

        parts = [tr("{} records").format(f"{progress.records:,}")]
        if self._total is not None:
            parts[0] += tr(" of {}").format(f"{self._total:,}")
        parts.append(tr("{} rows").format(f"{progress.rows:,}"))
        if progress.rejected:
            parts.append(tr("{} rejected").format(f"{progress.rejected:,}"))
        parts.append(format_elapsed_compact(progress.elapsed_seconds))
        if progress.part is not None:
            parts.append(tr("part {}").format(progress.part))
        eta = format_eta(progress.elapsed_seconds, progress.records, self._total)
        if eta:
            parts.append(eta)
        self._counts.setText("  ·  ".join(parts))
        self._log.appendPlainText(self._counts.text())
        scrollbar = self._log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _finish(self) -> None:
        """Settle the widgets, and say which of the four endings this was.

        ★ **Criterion E's payload, and the reason this dispatches on the state rather than
        on ``run.killed``.** Two endings used to be the same ending: a run the user stopped
        and a run a signal ended. Both are non-zero, both leave work on disk, and both were
        reported as "cancelled" -- which tells a user who pressed Ctrl-C that they
        themselves cancelled the run, and gives a script-reading colleague the wrong idea
        about whether it is safe to start again. The CLI draws the same distinction
        (exit code 3 against exit code 1, documented as wanting *opposite* reactions), and
        the status line now draws it too.

        The CLI's own line for an interrupted run ("interrupted: the run was interrupted by
        SIGINT") is not repeated here. It names the signal, which a person looking at a
        window cannot act on, and replacing it with a word that separates the two cases
        says more in fewer characters. The specifics are in the run report on disk, and the
        window's own panels report what was left behind.
        """
        run = self._run_result
        state = self.state
        self._start.setEnabled(True)
        self._cancel.setEnabled(False)
        if run is None:
            return
        if state is RunState.CANCELLED:
            self._counts.setText(tr("cancelled"))
            self._set_status_pill(tr("cancelled"), "warning")
            self._log.appendPlainText(tr("cancelled"))
            return
        if state is RunState.FINISHED:
            summary = run.summary if isinstance(run.summary, dict) else {}
            rows = summary.get("rows")
            elapsed = summary.get("elapsed_seconds")
            if not isinstance(elapsed, (int, float)):
                elapsed = (
                    self._last_progress.elapsed_seconds if self._last_progress is not None else 0.0
                )
            self._bar.setRange(0, 100)
            self._animate_bar(100)
            self._percent.setText("100%")
            self._set_status_pill(tr("finished"), "success")
            if isinstance(rows, int):
                self._stat_rows.set_value(f"{rows:,}")
            self._stat_elapsed.set_value(format_elapsed_compact(float(elapsed)))
            if isinstance(rows, int):
                self._counts.setText(
                    tr("finished — {} rows").format(f"{rows:,}")
                    + "  ·  "
                    + format_elapsed_compact(float(elapsed))
                )
            else:
                self._counts.setText(
                    tr("finished") + "  ·  " + format_elapsed_compact(float(elapsed))
                )
            self._log.appendPlainText(self._counts.text())
            self.scroll_to_top()
            return
        if state is RunState.INTERRUPTED:
            self._counts.setText(tr("interrupted — a signal ended this run"))
            self._set_status_pill(tr("interrupted"), "warning")
            self._log.appendPlainText(self._counts.text())
            return
        # The CLI's own messages are written to be read, so the first one is what the
        # user sees; the rest are kept for the detail view that comes with the error
        # panel, and are never discarded.
        first = next((line for line in run.warnings if line.strip()), None)
        self._counts.setText(first or tr("failed with exit code {}").format(run.exit_code))
        self._set_status_pill(tr("failed"), "error")
        self._log.appendPlainText(self._counts.text())


def read_report_rows(report_path: Path) -> int | None:
    """Rows from a ``run-report.json``. Used to check the bar against the record.

    Kept here rather than inline so the comparison the brief asks for -- the number the
    progress bar ended on versus the number in the report -- can be made in a test
    without a window.
    """
    if not report_path.is_file():
        return None
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    rows = payload.get("rows")
    return rows if isinstance(rows, int) else None


def _read_mapping(path: Path) -> dict[str, object]:
    """The config file as a plain mapping, whatever syntax it is written in.

    Both spellings the CLI accepts are handled, because the file dialog offers both and a
    user who saved JSON should not be told their config is unreadable.
    """
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        payload = json.loads(text)
    else:
        import yaml

        payload = yaml.safe_load(text)
    if not isinstance(payload, dict):
        raise ConfigError(f"{path} does not contain a config mapping")
    return payload
