"""The structure panel: run ``inspect``, then show what it found.

**Nothing here parses XML.** The window never sees the document -- that is the whole
point of the project, and a panel that read the file to build its tables would put a
multi-gigabyte document into the window's memory. Everything on screen comes from
``inspect --json``, read through :mod:`gigaxml.gui.inspect_report`, which is the layer
that knows the JSON is a contract and the warnings on stderr are not.

**The same threading rule as the execution panel.** ``CliProcess`` calls back on its
reader thread; Qt widgets belong to the thread that made them. So the callbacks record
and the timer drains. See :mod:`gigaxml.gui.panels.execution` for the full reasoning.

**This panel owns its own process.** It does not borrow the execution panel's, and the
two therefore cannot cancel each other. That is worth stating because the shared plumbing
is exactly where such a coupling would creep in, and cancelling one run while another is
still going is a thing a user will do.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyleOptionHeader,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gigaxml.errors import InspectionError
from gigaxml.gui.inspect_report import Candidate, InspectReport, parse_report, paths_to_csv
from gigaxml.gui.widgets import (
    EmptyState,
    ErrorCard,
    PageHeader,
    SectionCard,
    SpinBox,
    make_button,
    scrollable_content,
)
from gigaxml.inspection.candidate_config import render_config
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.i18n import tr
from gigaxml.workbench.run_state import RunState, state_of
from gigaxml.workbench.sampling import (
    SampledTable,
    discard_run_directory,
    make_run_directory,
    sample_args,
    table_from,
)

#: How often the UI thread drains what the reader thread collected. Matches the execution
#: panel; the reasoning is there.
PUMP_INTERVAL_MS = 50

#: How many records to sample when showing a candidate's example values. One: the side
#: panel has a line per field, and the point is to show what a value *looks like* rather
#: than to describe the column.
EXAMPLE_ROWS = 1

#: The path column never shrinks below this: at the minimum window width the other
#: columns would otherwise squeeze it to a few characters and hide what the row is.
_PATH_MIN_WIDTH = 160

#: Nested paths can be long enough to crowd out the path column. The cell elides its
#: text and carries the full value in a tooltip.
_NESTED_COLUMN_WIDTH = 140

#: Where the report's own index is kept on a candidate row.
#:
#: **Not the same as the row number.** Sorting is enabled, so the row the user clicked is
#: not the position of that candidate in the report. Reading the two as one shows the
#: wrong candidate's detail -- which looks like a working panel until somebody sorts.
_REPORT_INDEX_ROLE = Qt.ItemDataRole.UserRole


class _NumericItem(QTableWidgetItem):
    """A table cell that sorts as a number while displaying formatted text.

    ``QTableWidgetItem`` sorts on its display text, which puts 10 before 9 and 1.0 before
    0.9 -- a path table ordered that way is worse than an unsorted one, because it looks
    deliberate. The sort key is kept beside the text rather than replacing it, so the
    column still reads as ``1,164,800`` and not as ``1164800``.
    """

    def __init__(self, text: str, key: float) -> None:
        super().__init__(text)
        self._key = key

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericItem):
            return self._key < other._key
        # **Not `super().__lt__(other)`.** PySide6 dispatches that back into this override
        # and recurses until the stack runs out, which takes the window down rather than
        # raising where the comparison happened. Comparing the display text is what the
        # base class would have done, done explicitly.
        return self.text() < other.text()


class _CandidateScoreItem(_NumericItem):
    """Sorts candidates by score, with ties broken in favour of the record path.

    Every candidate of a document often has the same score, and a sort on equal keys
    used to leave them in whatever order the view happened to hold -- the nested
    ``tags``/``price``/``manufacturer`` rows above the top-level ``product`` record.
    The key adds two tie-breakers that hold under the descending sort the view uses:
    top-level candidates first, then the shorter path, then the path itself so the
    order is deterministic.
    """

    def __init__(self, text: str, key: float, *, nested: bool, path: str) -> None:
        super().__init__(text, key)
        self._composite = (key, 0 if nested else 1, -len(path), path)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _CandidateScoreItem):
            return self._composite < other._composite
        return super().__lt__(other)


class _StructureHeader(QHeaderView):
    """Size each section to its own header, not to a sort-arrow gutter in every column.

    ``QHeaderView`` reserves the sort indicator's width in every section while sorting is
    enabled. At 175% scaling that added roughly 30 px per column, which pushed the path
    table past the 900 px viewport even after the long headers were wrapped. Only the
    sorted section actually paints an indicator, so only that section asks for its width.
    """

    def _header_option(self, logical_index: int, text: str) -> QStyleOptionHeader:
        option = QStyleOptionHeader()
        option.initFrom(self)
        option.text = text
        option.section = logical_index
        option.orientation = self.orientation()
        option.position = QStyleOptionHeader.SectionPosition.Middle
        option.selectedPosition = QStyleOptionHeader.SelectedPosition.NotAdjacent
        if self.isSortIndicatorShown() and logical_index == self.sortIndicatorSection():
            option.sortIndicator = (
                QStyleOptionHeader.SortIndicator.SortDown
                if self.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
                else QStyleOptionHeader.SortIndicator.SortUp
            )
        return option

    def _text_width(self, text: str) -> int:
        metrics = self.fontMetrics()
        lines = text.splitlines() or [""]
        return max(metrics.horizontalAdvance(line) for line in lines)

    def width_for(self, logical_index: int, text: str) -> int:
        """The section width ``text`` needs, including the indicator when it is sorted."""
        option = self._header_option(logical_index, text)
        size = self.style().sizeFromContents(
            QStyle.ContentsType.CT_HeaderSection, option, QSize(0, 0), self
        )
        return max(size.width(), self._text_width(text))

    def sectionSizeFromContents(self, logical_index: int) -> QSize:  # noqa: N802 (Qt naming)
        model = self.model()
        text = ""
        if model is not None:
            text = str(
                model.headerData(logical_index, self.orientation(), Qt.ItemDataRole.DisplayRole)
                or ""
            )
        option = self._header_option(logical_index, text)
        size = self.style().sizeFromContents(
            QStyle.ContentsType.CT_HeaderSection, option, QSize(0, 0), self
        )
        return QSize(max(size.width(), self._text_width(text)), size.height())


def _wrapped_header(label: str) -> str:
    """Break a two-word header over two lines for the narrow path table."""
    first, separator, rest = label.partition(" ")
    return f"{first}\n{rest}" if separator and rest else label


CANDIDATE_HEADERS = ["path", "score", "count", "shape consistency", "nested inside"]
PATH_HEADERS = ["path", "count", "depth", "children", "shape consistency", "distinct shapes"]


def _headers(headers: list[str]) -> list[str]:
    """The table headers as displayed. The constants stay the identity tests know."""
    return [tr(header) for header in headers]


class StructurePanel(QWidget):
    """Analyse a document in the background and present the result."""

    #: Emitted with the :class:`~gigaxml.gui.inspect_report.Candidate` the user selected,
    #: or ``None`` when the selection is cleared. The window passes it to the field panel.
    candidate_changed = Signal(object)

    #: Emitted when a new report has been parsed. The window passes its namespaces and its
    #: path list to the field panel, which is what completes the path boxes.
    report_changed = Signal()

    #: Emitted when the empty state's action asks to open a document.
    open_document_requested = Signal()

    #: Emitted when an error card action asks to jump to the field panel.
    fields_requested = Signal()

    #: Emitted with the failure text so the document panel can mark the parse failed.
    analysis_failed = Signal(str)

    #: Emitted when a report has been parsed successfully.
    analysis_succeeded = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source: Path | None = None
        self._process: CliProcess | None = None
        self._run_result: RunResult | None = None
        self._report: InspectReport | None = None

        # Example values. The config comes from the parser-free renderer and one
        # ``sample`` child produces the row, so the chain keeps its own queue, process
        # and timer. Sharing the analysis pump would make "the analysis finished"
        # indistinguishable from "the values arrived", and the existing tests wait on
        # exactly that distinction.
        self._example_steps: list[list[str]] = []
        self._example_process: CliProcess | None = None
        #: ★ **The chain's state lives on ``_example_process`` too**, for the same reason
        #: the analysis's does: one child, one state, and no second flag beside it that can
        #: say something different. The chain is deliberately *not* the same state -- two
        #: children can be in flight at once here, which is exactly why it keeps its own
        #: pump -- so this is a second instance of the model, not a shared one.
        self._example_step_result: RunResult | None = None
        self._example_step_generation = 0
        #: Which selection the chain in flight belongs to. A user clicking down the
        #: candidate list starts a chain per click, and the ones they have moved past are
        #: still running; without this, the first one to report back would be shown
        #: against whichever row happens to be selected by then.
        self._example_generation = 0
        self._example_table: SampledTable | None = None
        self._example_failure = ""
        self._example_directory: Path | None = None
        self._example_output: Path | None = None
        self._example_for: int | None = None

        self._build()

        self._pump = QTimer(self)
        self._pump.setInterval(PUMP_INTERVAL_MS)
        self._pump.timeout.connect(self._drain)

        self._example_pump = QTimer(self)
        self._example_pump.setInterval(PUMP_INTERVAL_MS)
        self._example_pump.timeout.connect(self._drain_examples)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        self._scroll, content = scrollable_content(self, "structure")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(20)

        self._header = PageHeader(
            self,
            eyebrow=tr("STEP 02 · INSPECT"),
            title=tr("See what the document is made of."),
            description=tr("Run inspect once and share its report with the rest of the workbench."),
            accent=tr("made of"),
        )
        self._analyze = make_button(tr("Analyse"), self, kind="primary", icon_name="search")
        self._analyze.setEnabled(False)
        self._analyze.clicked.connect(self.analyze)
        self._cancel = make_button(tr("Cancel"), self, kind="ghost", icon_name="stop")
        self._cancel.clicked.connect(self.cancel)
        self._cancel.setEnabled(False)
        self._header.add_action(self._analyze)
        self._header.add_action(self._cancel)
        layout.addWidget(self._header)

        self._empty_card = SectionCard(self)
        self._empty = EmptyState(
            self._empty_card,
            icon="structure",
            title=tr("Open a document to analyse"),
            description=tr(
                "Analyse needs a document. Open one on the Document page, then come back "
                "to see its record candidates and namespaces."
            ),
            action_text=tr("Open document…"),
            hint=tr("The analysis runs in the CLI child process, never in this window."),
        )
        self._empty.action_clicked.connect(self.open_document_requested.emit)
        self._empty_card.add_widget(self._empty)
        layout.addWidget(self._empty_card)

        self._error_card = ErrorCard(self, title=tr("Analysis failed"))
        self._error_card.add_action(tr("Retry"), self.analyze, kind="primary")
        self._error_card.add_action(tr("Go to Fields"), self.fields_requested.emit)
        layout.addWidget(self._error_card)

        self._controls_card = SectionCard(self, title=tr("Analysis settings"))
        controls = QHBoxLayout()
        controls.addWidget(QLabel(tr("max paths"), self._controls_card))
        self._max_paths = SpinBox(self._controls_card)
        self._max_paths.setRange(0, 100_000_000)
        self._max_paths.setSpecialValueText(tr("default"))
        self._max_paths.setValue(0)
        self._max_paths.setToolTip(
            tr(
                "Stop tracking distinct paths after this many. Off uses inspect's own default. "
                "Hitting the cap is reported in the warnings, never silently."
            )
        )
        controls.addWidget(self._max_paths)
        self._status = QLabel(tr("no document analysed"), self._controls_card)
        self._status.setObjectName("structure_status")
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._status.setWordWrap(True)
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._status.setMinimumWidth(1)
        controls.addWidget(self._status, 1)
        self._controls_card.add_layout(controls)

        # Every warning in one place. Showing three of the five would be worse than
        # showing none: the reader would believe the picture was complete.
        self._warnings = QLabel("", self._controls_card)
        self._warnings.setObjectName("structure_warnings")
        self._warnings.setWordWrap(True)
        self._warnings.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._controls_card.add_widget(self._warnings)

        self._search = QLineEdit(self._controls_card)
        self._search.setPlaceholderText(tr("filter rows by path…"))
        self._search.textChanged.connect(self._apply_filter)
        self._controls_card.add_widget(self._search)
        layout.addWidget(self._controls_card)

        splitter = QSplitter(Qt.Orientation.Vertical, self)
        self._splitter = splitter

        self._candidate_labels = _headers(CANDIDATE_HEADERS)
        self._path_labels = _headers(PATH_HEADERS)
        self._path_header_wrapped = False

        self._candidates_card = SectionCard(splitter, title=tr("Record candidates"))
        self._candidates = QTableWidget(0, len(CANDIDATE_HEADERS), self._candidates_card)
        self._candidates.setHorizontalHeader(
            _StructureHeader(Qt.Orientation.Horizontal, self._candidates)
        )
        self._candidates.setObjectName("candidate_table")
        self._candidates.setHorizontalHeaderLabels(self._candidate_labels)
        self._candidates.setSortingEnabled(True)
        self._candidates.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._candidates.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._candidates.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._candidates.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._candidates.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._candidates.setWordWrap(False)
        self._candidates.setMinimumHeight(140)
        self._candidates.setToolTip(
            tr("Scroll inside this table to see every candidate; click a row to inspect it.")
        )
        self._candidates.itemSelectionChanged.connect(self._show_selected_candidate)
        candidates_header = self._candidates.horizontalHeader()
        candidates_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for column in range(1, len(CANDIDATE_HEADERS) - 1):
            candidates_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        candidates_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self._candidates.setColumnWidth(0, _PATH_MIN_WIDTH)
        self._candidates.setColumnWidth(4, _NESTED_COLUMN_WIDTH)
        candidates_header.sortIndicatorChanged.connect(self._fit_structure_tables)
        self._candidates.viewport().installEventFilter(self)
        self._candidates_card.add_widget(self._candidates, 1)
        splitter.addWidget(self._candidates_card)

        self._detail_card = SectionCard(splitter, title=tr("Selected candidate"))
        self._detail = QTextBrowser(self._detail_card)
        self._detail.setObjectName("candidate_detail")
        self._detail_card.add_widget(self._detail, 1)
        splitter.addWidget(self._detail_card)

        self._namespaces_card = SectionCard(splitter, title=tr("Namespaces"))
        self._namespaces = QTextBrowser(self._namespaces_card)
        self._namespaces.setObjectName("namespace_panel")
        self._namespaces_card.add_widget(self._namespaces, 1)
        splitter.addWidget(self._namespaces_card)

        self._paths_card = SectionCard(splitter, title=tr("All paths"))
        self._paths = QTableWidget(0, len(PATH_HEADERS), self._paths_card)
        self._paths.setHorizontalHeader(_StructureHeader(Qt.Orientation.Horizontal, self._paths))
        self._paths.setObjectName("path_table")
        self._paths.setHorizontalHeaderLabels(self._path_labels)
        self._paths.setSortingEnabled(True)
        self._paths.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        paths_header = self._paths.horizontalHeader()
        paths_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self._paths.setColumnWidth(0, _PATH_MIN_WIDTH)
        for column in range(1, len(PATH_HEADERS)):
            paths_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        paths_header.sortIndicatorChanged.connect(self._fit_structure_tables)
        self._paths.viewport().installEventFilter(self)
        self._paths_card.add_widget(self._paths, 1)

        export_row = QHBoxLayout()
        self._export = make_button(
            tr("Export paths as CSV…"), self._paths_card, kind="secondary", icon_name="save"
        )
        self._export.clicked.connect(self.choose_export_path)
        self._export.setEnabled(False)
        export_row.addStretch(1)
        export_row.addWidget(self._export)
        self._paths_card.add_layout(export_row)
        splitter.addWidget(self._paths_card)

        layout.addWidget(splitter, 1)
        self._show_empty(True)

    def _show_empty(self, empty: bool) -> None:
        self._empty_card.setVisible(empty)
        self._controls_card.setVisible(not empty)
        self._splitter.setVisible(not empty)

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 (Qt naming)
        if event.type() == QEvent.Type.Resize:
            if watched is self._candidates.viewport():
                self._fit_candidates()
            elif watched is self._paths.viewport():
                self._fit_paths()
        return super().eventFilter(watched, event)  # type: ignore[arg-type]

    def _fit_structure_tables(self, *_args: object) -> None:
        """Refit after a sort changes which section paints the indicator."""
        self._fit_candidates()
        self._fit_paths()

    def _fit_candidates(self) -> None:
        """Keep the path column readable and let the nested column give up width first."""
        table = self._candidates
        viewport = table.viewport().width()
        if viewport <= 0:
            return
        header = table.horizontalHeader()
        others = sum(header.sectionSize(column) for column in (1, 2, 3))
        available = viewport - _PATH_MIN_WIDTH - others - 1
        nested = min(_NESTED_COLUMN_WIDTH, max(available, 0))
        if table.columnWidth(4) != nested:
            table.setColumnWidth(4, nested)
        width = max(_PATH_MIN_WIDTH, viewport - others - nested - 1)
        if table.columnWidth(0) != width:
            table.setColumnWidth(0, width)

    def _fit_paths(self) -> None:
        """Fit the six-column path table, wrapping long headers when the window is narrow."""
        table = self._paths
        viewport = table.viewport().width()
        if viewport <= 0:
            return
        header = table.horizontalHeader()
        single = [
            header.width_for(column, self._path_labels[column])
            for column in range(1, len(self._path_labels))
        ]
        wrap = sum(single) > viewport - _PATH_MIN_WIDTH - 1
        if wrap != self._path_header_wrapped:
            self._path_header_wrapped = wrap
            for column, label in enumerate(self._path_labels):
                item = table.horizontalHeaderItem(column)
                if item is not None:
                    item.setText(_wrapped_header(label) if wrap else label)
            for column in range(1, len(self._path_labels)):
                table.resizeColumnToContents(column)
        others = sum(header.sectionSize(column) for column in range(1, len(self._path_labels)))
        width = max(_PATH_MIN_WIDTH, viewport - others - 1)
        if table.columnWidth(0) != width:
            table.setColumnWidth(0, width)

    # -- what is being analysed -------------------------------------------

    def set_document(self, path: Path | str | None) -> None:
        """Point the panel at a document. Does not start anything."""
        self._source = Path(path) if path is not None else None
        self._status.setText(
            tr("ready to analyse {}").format(self._source) if self._source else tr("no document")
        )
        self._analyze.setEnabled(self._source is not None)
        self._show_empty(self._source is None)
        self._error_card.clear()

    def document(self) -> Path | None:
        return self._source

    def restore_report(self, report: InspectReport) -> None:
        """Put a finished analysis back on screen without re-running ``inspect``.

        A language switch rebuilds the window; the report the old window already had is
        still valid, so the replacement fills its tables from it and announces it to the
        panels that share it.
        """
        self._report = report
        self._fill(report)
        self.report_changed.emit()

    def select_report_index(self, index: int) -> None:
        """Select the candidate whose report index is ``index``, whatever the view order."""
        for row in range(self._candidates.rowCount()):
            item = self._candidates.item(row, 0)
            if item is not None and item.data(_REPORT_INDEX_ROLE) == index:
                self._candidates.selectRow(row)
                return

    # -- running -----------------------------------------------------------

    def build_args(self) -> list[str]:
        """The CLI arguments this panel's controls describe.

        Public and separate from :meth:`analyze` for the same reason the execution panel's
        is: the mapping from controls to arguments is the part that can be wrong, and it
        can be checked without starting a process.
        """
        if self._source is None:
            raise ValueError("no document to analyse")
        args = ["inspect", str(self._source), "--json"]
        limit = self._max_paths.value()
        if limit > 0:
            args += ["--max-paths", str(limit)]
        return args

    def set_max_paths(self, limit: int) -> None:
        """Cap the walk. Zero means ``inspect``'s own default."""
        self._max_paths.setValue(limit)

    def analyze(self) -> None:
        """Start ``inspect --json``. Returns as soon as the child is started."""
        if self._source is None:
            self._status.setText(tr("open a document first"))
            return
        if self._process is not None and self._process.is_running:
            return

        self._run_result = None
        self._report = None
        self._clear_tables()
        self._error_card.clear()
        self._status.setText(tr("analysing…"))
        self._analyze.setEnabled(False)
        self._cancel.setEnabled(True)

        process = CliProcess(
            self.build_args(),
            on_finished=self._note_finished,  # reader thread: record only
        )
        self._process = process
        process.start()
        self._pump.start()

    def _note_finished(self, run: RunResult) -> None:
        """Reader thread. Records the outcome; touches no widget.

        **No flag: the child already knows how the run ended.** See
        :meth:`gigaxml.gui.panels.execution.ExecutionPanel.state` for why a panel-held
        boolean is the thing being removed.
        """
        self._run_result = run

    @property
    def state(self) -> RunState:
        """Where the analysis in hand is, as one value.

        Read from the child rather than kept here -- see
        :meth:`gigaxml.gui.panels.execution.ExecutionPanel.state` for why.
        """
        return state_of(self._process)

    def cancel(self) -> None:
        """Stop the child and wait for it to actually be gone."""
        if self._process is None:
            return
        self._cancel.setEnabled(False)
        self._status.setText(tr("cancelling…"))
        self._process.kill()

    def shutdown(self) -> None:
        """Give up what the window cannot clean up when it closes.

        **Qt does not deliver ``closeEvent`` to a child widget.** Closing the window hides
        and destroys the panels rather than closing them, so without this a panel that is
        only hidden keeps **two** children running -- the analysis and the example chain --
        keeps both pumps firing at a window nobody is looking at, and never discards the
        example directory. Measured: a test session leaves ``gigaxml-examples-*`` directories
        behind, each holding a finished run's ``run-report.json``, and the reader threads of
        those abandoned children are still alive while the next test runs.
        """
        # Idempotent: the window closes this panel and a test may also close the
        # panel itself, and both routes land here. Without this, anything that
        # destroys the C++ objects (deleteLater, say) runs twice, and the second
        # pass touches what the first one freed.
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        self._cancel_example_chain()
        discard_run_directory(self._example_directory)
        self._example_directory = None
        process = self._process
        self._process = None
        if process is not None:
            process.kill()
        self._pump.stop()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        """Also correct when the panel itself is closed, as a test may do."""
        self.shutdown()
        super().closeEvent(event)

    def is_running(self) -> bool:
        return self._process is not None and self._process.is_running

    def pid(self) -> int | None:
        """The child's PID while it runs, so a caller can look for it from outside.

        ``result.killed`` is evidence from inside this process. A PID is evidence anyone
        can check, including for a grandchild that outlived its parent.
        """
        return None if self._process is None else self._process.pid

    def run_result(self) -> RunResult | None:
        return self._run_result

    def report(self) -> InspectReport | None:
        """The parsed report, or ``None`` until a run has succeeded."""
        return self._report

    def error_card(self) -> ErrorCard:
        return self._error_card

    def empty_state(self) -> EmptyState:
        return self._empty

    # -- the UI-thread pump ------------------------------------------------

    def _drain(self) -> None:
        if self.state.is_terminal:
            self._pump.stop()
            self._finish()

    def _finish(self) -> None:
        run = self._run_result
        self._analyze.setEnabled(self._source is not None)
        self._cancel.setEnabled(False)
        if run is None:
            return
        if self.state is RunState.CANCELLED:
            self._status.setText(tr("cancelled"))
            return
        if self.state is RunState.INTERRUPTED:
            # ★ A signal ended the inspect rather than the user, which used to be reported
            # as "cancelled" or as a failure with a number in it. The report is written
            # either way, so the path table below it is as complete as the signal allowed.
            self._status.setText(tr("inspect was interrupted"))
            return
        report = parse_report(run.summary)
        if report is None:
            first = next((line for line in run.warnings if line.strip()), None)
            detail = first or tr("inspect failed with exit code {}").format(run.exit_code)
            self._status.setText(tr("analysis failed"))
            self._error_card.set_error(detail, title=tr("Analysis failed"))
            self.analysis_failed.emit(detail)
            return
        self._report = report
        self._error_card.clear()
        self._fill(report)
        self.report_changed.emit()
        self.analysis_succeeded.emit()

    # -- filling the tables ------------------------------------------------

    def _clear_tables(self) -> None:
        self._candidates.setRowCount(0)
        self._paths.setRowCount(0)
        self._detail.setPlainText("")
        self._namespaces.setPlainText("")
        self._warnings.setText("")
        self._export.setEnabled(False)

    def _fill(self, report: InspectReport) -> None:
        self._fill_candidates(report)
        self._fill_paths(report)
        self._fill_namespaces(report)
        self._fill_warnings(report)
        self._export.setEnabled(bool(report.paths))
        self._status.setText(
            tr("{} elements · {} candidates · {} paths").format(
                f"{report.elements_seen:,}", len(report.candidates), f"{len(report.paths):,}"
            )
        )

    def _fill_candidates(self, report: InspectReport) -> None:
        self._candidates.setSortingEnabled(False)
        self._candidates.setRowCount(len(report.candidates))
        for row, candidate in enumerate(report.candidates):
            # The nesting is read from the JSON rather than inferred from the path text:
            # that field exists precisely because the text is ambiguous.
            nested = candidate.nested_inside or ""
            path_item = QTableWidgetItem(candidate.path)
            path_item.setData(_REPORT_INDEX_ROLE, row)
            path_item.setToolTip(candidate.path)
            nested_item = QTableWidgetItem(tr("[inside {}]").format(nested) if nested else "")
            nested_item.setToolTip(nested)
            cells: list[QTableWidgetItem] = [
                path_item,
                _CandidateScoreItem(
                    f"{candidate.score:.3f}",
                    candidate.score,
                    nested=bool(nested),
                    path=candidate.path,
                ),
                _NumericItem(f"{candidate.count:,}", candidate.count),
                _NumericItem(f"{candidate.shape_consistency:.1%}", candidate.shape_consistency),
                nested_item,
            ]
            for column, item in enumerate(cells):
                if not item.toolTip():
                    item.setToolTip(item.text())
                self._candidates.setItem(row, column, item)
        self._candidates.setSortingEnabled(True)
        # The view's default indicator is column 0 descending, which put the nested
        # sub-paths above the record path. The best-scoring candidate belongs at the top.
        self._candidates.sortItems(1, Qt.SortOrder.DescendingOrder)
        self._apply_filter()
        self._fit_candidates()

    def _fill_paths(self, report: InspectReport) -> None:
        self._paths.setSortingEnabled(False)
        self._paths.setRowCount(len(report.paths))
        for row, entry in enumerate(report.paths):
            cells: list[QTableWidgetItem] = [
                QTableWidgetItem(entry.path),
                _NumericItem(f"{entry.count:,}", entry.count),
                _NumericItem(str(entry.depth), entry.depth),
                QTableWidgetItem(tr("yes") if entry.has_children else tr("no")),
                _NumericItem(f"{entry.shape_consistency:.1%}", entry.shape_consistency),
                _NumericItem(str(entry.distinct_shapes), entry.distinct_shapes),
            ]
            for column, item in enumerate(cells):
                self._paths.setItem(row, column, item)
        self._paths.setSortingEnabled(True)
        self._fit_paths()
        self._apply_filter()

    def _fill_namespaces(self, report: InspectReport) -> None:
        lines: list[str] = []
        if report.namespaces:
            lines.append("prefix → URI")
            for prefix, uri in sorted(report.namespaces.items()):
                label = prefix if prefix else "<default>"
                lines.append(f"  {label} → {uri}")
        else:
            # **"Declares" was the wrong word, and this is a statement about the user's own
            # file.** ``namespaces`` is the map the *candidate records* resolve against,
            # not everything the document declares: a document can declare a prefix and
            # never use it, and this is then empty. Saying it declares none would be false
            # about their document -- and this panel is where the namespace advice sends
            # them, so being wrong here is worse than being vague.
            lines.append(
                tr("no candidate records were found, so there are no namespaces to show")
                if not report.candidates
                else tr("the records found use no namespace prefixes")
            )
        if report.shadowed_prefixes:
            lines.append("")
            lines.append(tr("rebound prefixes (they mean more than one thing):"))
            for prefix in report.shadowed_prefixes:
                lines.append(f"  {prefix}")
        if report.unmapped_namespaces:
            lines.append("")
            lines.append(tr("namespaces used with no prefix:"))
            for uri in report.unmapped_namespaces:
                lines.append(f"  {uri}")
        self._namespaces.setPlainText("\n".join(lines))

    def _fill_warnings(self, report: InspectReport) -> None:
        lines = report.warnings()
        if not lines:
            self._warnings.setText("")
            return
        # Truncation first and in its own words: it is the one that means "what you are
        # about to read is not the whole document", and a reader who skims must not miss
        # it among the rest.
        ordered = [line for line in lines if "stopped at" in line]
        ordered += [line for line in lines if line not in ordered]
        self._warnings.setText("\n".join(f"⚠ {line}" for line in ordered))

    # -- searching ---------------------------------------------------------

    def set_filter(self, text: str) -> None:
        """The filter the search box applies. Public so it can be driven in a test."""
        self._search.setText(text)

    def _apply_filter(self) -> None:
        needle = self._search.text().strip().lower()
        for table in (self._candidates, self._paths):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                text = item.text().lower() if item is not None else ""
                table.setRowHidden(row, bool(needle) and needle not in text)

    def visible_path_rows(self) -> int:
        """How many path rows the filter is currently showing."""
        return sum(1 for row in range(self._paths.rowCount()) if not self._paths.isRowHidden(row))

    # -- the side panel ----------------------------------------------------

    def select_candidate(self, row: int) -> None:
        """Select a candidate row, which is what fills the detail pane."""
        self._candidates.selectRow(row)

    def _show_selected_candidate(self) -> None:
        report = self._report
        if report is None:
            return
        row = self._candidates.currentRow()
        if row < 0:
            return
        item = self._candidates.item(row, 0)
        stored = item.data(_REPORT_INDEX_ROLE) if item is not None else None
        # The index from the row, not the row number: sorting reorders the view, and using
        # the row as an index would quietly show a different candidate than the one the
        # user clicked.
        if not isinstance(stored, int) or not 0 <= stored < len(report.candidates):
            return
        self._request_example_values(stored)
        # Rendered after the request, not before: the first paint has to show that values
        # are on their way, and painting first would show "(none)" for the moment before
        # the child starts.
        self._render_detail()
        self.candidate_changed.emit(report.candidates[stored])

    def _render_detail(self) -> None:
        """Repaint the side panel for whatever is selected right now."""
        report = self._report
        index = self.selected_candidate_index()
        if report is None or index is None or not 0 <= index < len(report.candidates):
            return
        self._detail.setPlainText(
            _describe_candidate(
                report.candidates[index],
                examples=self._example_table,
                pending=self._example_pending(),
                failure=self._example_failure,
            )
        )

    # -- example values ----------------------------------------------------

    def _example_pending(self) -> bool:
        """Whether a sampling chain is in flight for the selected candidate."""
        return bool(self._example_steps) or self._example_process is not None

    def _request_example_values(self, index: int) -> None:
        """Start the chain that puts real values beside the field list.

        **The same sampling mechanism the preview uses**, which is what the brief asks
        for: the config comes from the parser-free renderer (the same bytes
        ``inspect --generate-config`` writes), and one ``sample`` child produces one
        record from it. Nothing here reads the document -- the values come out of a
        child process writing a file, exactly as they do in the preview panel.
        """
        source = self._source
        report = self._report
        if source is None:
            return
        already = index == self._example_for and (
            self._example_table is not None or self._example_pending()
        )
        if already:
            # Re-selecting the same row must not start a second chain: the table emits a
            # selection change on every rebuild, and each one would otherwise spawn two
            # more children. The values already in hand are left alone.
            return
        self._example_for = index
        self._example_table = None
        self._example_failure = ""
        # Whatever was in flight belongs to the previous selection, and its answer is no
        # longer wanted: stop it rather than let it report into a row it does not describe.
        self._cancel_example_chain()
        self._example_generation += 1
        # One directory at a time: clicking through fifty candidates should leave one
        # directory behind, not fifty.
        discard_run_directory(self._example_directory)
        self._example_directory = make_run_directory("gigaxml-examples-")
        config_path = self._example_directory / "config.yaml"
        self._example_output = self._example_directory / "sample.csv"
        try:
            if report is None:
                raise InspectionError(tr("no analysis report is available"))
            # 1-based, matching what `inspect` prints and what the table shows.
            config_path.write_text(
                render_config(report, candidate_index=index + 1), encoding="utf-8"
            )
        except (InspectionError, OSError) as exc:
            self._example_failure = str(exc)
            self._example_steps = []
            self._render_detail()
            return
        self._example_steps = [
            sample_args(source, config_path, EXAMPLE_ROWS, self._example_output),
        ]
        self._start_next_example_step(self._example_generation)

    def _cancel_example_chain(self) -> None:
        """Stop the chain in flight, if there is one, and forget it."""
        self._example_steps.clear()
        process = self._example_process
        # ★ **Released before the kill, and that ordering now does the work on its own.**
        # The line existed only because a flag had to be cleared after ``kill()``, which
        # waits for the callback that set it. With no flag there is nothing to undo: once
        # ``_example_process`` is ``None`` the chain reads ``IDLE`` and
        # :meth:`_drain_examples` stops looking at it whatever the callback does.
        self._example_process = None
        if process is not None:
            process.kill()
        self._example_pump.stop()

    def _start_next_example_step(self, generation: int) -> None:
        """Launch the next child in the chain, or finish if there is none left.

        ``generation`` is the selection this chain belongs to. A chain whose generation has
        been superseded stops here rather than starting another child.
        """
        if generation != self._example_generation:
            # ★ Releasing the child is what makes this a stop rather than a skip. Once the
            # state model replaced a one-shot flag, a settled answer left on the process
            # would be read again by every pump tick, for ever; a superseded chain has
            # nothing to continue either way.
            self._example_process = None
            self._example_pump.stop()
            return
        if not self._example_steps:
            self._example_process = None
            self._example_pump.stop()
            self._render_detail()
            return
        args = self._example_steps.pop(0)
        process = CliProcess(
            args,
            on_finished=lambda run, gen=generation: self._note_example_step(run, gen),
        )
        self._example_process = process
        process.start()
        self._example_pump.start()

    def _note_example_step(self, run: RunResult, generation: int) -> None:
        """Reader thread. Records the step's outcome and touches no widget.

        **No flag is stored here:** the step's state is on the child, set before this
        callback runs, so there is nothing in this method that could say otherwise.
        """
        self._example_step_result = run
        self._example_step_generation = generation

    @property
    def _example_step_done(self) -> bool:
        """★ **Whether the step in hand has settled -- derived, not stored.**

        **This is the one name M9's "delete the old flags outright" rule did not delete,
        and the reason is a frozen test that reads it:** ``test_gui_structure.py::
        test_cancelling_the_example_chain_leaves_the_flag_cleared`` asserts
        ``panel._example_step_done is False`` after a cancel, with no event loop turn in
        between. That assertion is the ordering subtlety this milestone would otherwise
        have lost -- that ``CliProcess.kill`` waits for the callback, so a flag cleared
        before the kill is set straight back -- so it was kept rather than the test edited.
        **Flagged for review: renaming it is a one-line change plus that one assertion, and
        this milestone did not make it.**

        It is a question rather than a flag, which is the part that matters. The old
        attribute was written by one method and read by another, across two threads; this
        one is computed from the child, so the callback *cannot* set it and cannot un-set
        it, and :meth:`_cancel_example_chain` gets the ordering right for free by releasing
        the reference before the kill. The private name is kept because the test that reads
        it is private-facing too, not because the flag was.
        """
        return state_of(self._example_process).is_terminal

    def _drain_examples(self) -> None:
        """UI thread. Advances the chain when a step reports back."""
        if not state_of(self._example_process).is_terminal:
            return
        if self._example_step_generation != self._example_generation:
            # The user has selected something else since this child started. Its answer
            # describes a row that is no longer the one on screen.
            return
        run = self._example_step_result
        if run is None:
            return
        example_state = state_of(self._example_process)
        if example_state is RunState.CANCELLED:
            self._example_failure = tr("sampling was cancelled")
            self._example_steps.clear()
            self._example_process = None
            self._example_pump.stop()
            self._render_detail()
            return
        if example_state is RunState.INTERRUPTED:
            self._example_failure = tr("sampling was interrupted")
            self._example_steps.clear()
            self._example_process = None
            self._example_pump.stop()
            self._render_detail()
            return
        if example_state is not RunState.FINISHED:
            first = next((line for line in run.warnings if line.strip()), None)
            self._example_failure = first or tr("sampling failed with exit code {}").format(
                run.exit_code
            )
            self._example_steps.clear()
            self._example_process = None
            self._example_pump.stop()
            self._render_detail()
            return
        if self._example_steps:
            # The config was written; now sample it.
            self._start_next_example_step(self._example_generation)
            return
        if self._example_output is not None:
            self._example_table = table_from(run.summary, self._example_output)
        self._example_process = None
        self._example_pump.stop()
        self._render_detail()

    def example_values(self) -> dict[str, str] | None:
        """The first sampled record as field-name to value, or ``None``.

        Exposed so a test can assert the values are real rather than that some text
        appeared, which is the difference the brief cares about.
        """
        table = self._example_table
        if table is None or not table.rows:
            return None
        return dict(zip(table.headers, table.rows[0], strict=False))

    def example_failure(self) -> str:
        return self._example_failure

    def example_directory(self) -> Path | None:
        """Where the sample behind the example values was written.

        Exposed because those files are the evidence that the values came from a child
        process rather than from anything in this one.
        """
        return self._example_directory

    def selected_candidate_index(self) -> int | None:
        """The report index of the selected candidate, or ``None``.

        Exposed so a test can assert that clicking a row selects *that* candidate after
        the view has been sorted, which is the failure this indirection exists to stop.
        """
        row = self._candidates.currentRow()
        if row < 0:
            return None
        item = self._candidates.item(row, 0)
        stored = item.data(_REPORT_INDEX_ROLE) if item is not None else None
        return stored if isinstance(stored, int) else None

    def detail_text(self) -> str:
        return self._detail.toPlainText()

    def warnings_text(self) -> str:
        return self._warnings.text()

    # -- export ------------------------------------------------------------

    def csv_text(self) -> str:
        """The path table as CSV, using the escaping the foundation already tests."""
        if self._report is None:
            return ""
        return paths_to_csv(self._report)

    def choose_export_path(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("Export paths"), "", "CSV (*.csv);;All files (*)"
        )
        if chosen:
            self.export_csv(Path(chosen))

    def export_csv(self, path: Path | str) -> None:
        """Write the path table. Raises nothing for an empty report; writes the header."""
        Path(path).write_text(self.csv_text(), encoding="utf-8")


def _labelled(label: str, value: str) -> str:
    """One aligned line of the side panel: a translated label, padded to the column."""
    return f"{tr(label):<18} {value}"


def _describe_candidate(
    candidate: Candidate,
    *,
    examples: SampledTable | None = None,
    pending: bool = False,
    failure: str = "",
) -> str:
    """The side panel's text for one candidate.

    The fields, the namespaces and the evidence all come from the JSON. **The example
    values do not, because ``inspect --json`` does not carry any** -- ``value_sampling``
    reports only whether sampling was truncated. They come from sampling the candidate
    through the same mechanism the preview panel uses, which is a child process writing a
    file; nothing here reads the document.
    """
    lines = [
        candidate.path,
        "",
        _labelled("score", f"{candidate.score:.4f}"),
        _labelled("occurrences", f"{candidate.count:,}"),
        _labelled("shape consistency", f"{candidate.shape_consistency:.1%}"),
        _labelled("repeat score", f"{candidate.repeat_score:.3f}"),
        _labelled("depth", str(candidate.depth)),
        _labelled("nested inside", candidate.nested_inside or tr("(top level)")),
    ]
    if candidate.child_tags:
        lines += ["", tr("child elements")]
        lines += [f"  {tag}" for tag in candidate.child_tags]
    if candidate.attribute_names:
        lines += ["", tr("attributes")]
        lines += [f"  {name}" for name in candidate.attribute_names]
    lines += ["", tr("namespaces")]
    if candidate.namespaces:
        for prefix, uri in sorted(candidate.namespaces.items()):
            lines.append(f"  {prefix if prefix else '<default>'} → {uri}")
    else:
        lines.append(f"  {tr('(none)')}")
    if candidate.missing_namespaces:
        lines += ["", tr("namespaces used with no prefix")]
        lines += [f"  {uri}" for uri in candidate.missing_namespaces]
    lines += _example_lines(examples, pending=pending, failure=failure)
    if candidate.evidence:
        lines += ["", tr("why it was proposed"), f"  {candidate.evidence}"]
    return "\n".join(lines)


def _example_lines(
    examples: SampledTable | None,
    *,
    pending: bool,
    failure: str,
) -> list[str]:
    """The example-values section, which says which of the three states it is in.

    A section that simply vanishes while sampling would leave the reader unable to tell
    "no values exist" from "they are still coming".
    """
    if failure:
        return ["", tr("example values"), f"  {tr('could not be sampled: {}').format(failure)}"]
    if examples is None:
        return [
            "",
            tr("example values"),
            f"  {tr('sampling…')}" if pending else f"  {tr('(none)')}",
        ]
    if not examples.rows:
        return [
            "",
            tr("example values"),
            f"  {tr('the sample held no records, so there is nothing to show')}",
        ]
    lines = ["", tr("example values (first {} of a sample)").format(len(examples.rows))]
    for header, value in zip(examples.headers, examples.rows[0], strict=False):
        lines.append(f"  {header} = {value}")
    if examples.rejected:
        lines.append(f"  {tr('({} record(s) were rejected)').format(examples.rejected)}")
    return lines
