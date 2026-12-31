"""The main window.

A shell around the panels, with the menus and the status line. The window is arranged so
that adding a panel is adding a tab rather than rearranging everything.

**The tabs are in the order the work is done.** A document is opened, its structure is
analysed, the fields to extract are configured from what was found, the result is
previewed, and then the extraction is run. The window is where the panels are introduced
to each other -- no panel imports another, and each is driven through the same small set
of methods a test would use.

**Drops are handled here as well as in the document panel.** Qt delivers a drop to the
widget under the cursor, and a user aiming at the window's edges, the tab bar or the
status line is aiming at the window, not at the panel inside it. Refusing those would
make the feature work only when the pointer happened to be over one particular widget.
Both handlers go through the same ``open_document`` call, so there is still one way to
open a document.
"""

from __future__ import annotations

import contextlib
import platform
import sys
from collections.abc import Callable
from html import escape
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gigaxml.checkpoint import CheckpointError
from gigaxml.errors import GigaXMLError
from gigaxml.gui.error_advice import (
    KIND_CHECK_CONFIG,
    KIND_CHECKPOINT,
    KIND_FREE_TARGET,
    KIND_INTERRUPTED,
    KIND_NAMESPACES,
    KIND_QUARANTINE,
)
from gigaxml.gui.icons import TAB_ICON_NAMES, menu_icon, tab_icon
from gigaxml.gui.logo import logo_icon, logo_pixmap
from gigaxml.gui.panels.batch import BatchPanel
from gigaxml.gui.panels.document import DocumentPanel
from gigaxml.gui.panels.errors import ErrorPanel
from gigaxml.gui.panels.execution import ExecutionPanel
from gigaxml.gui.panels.fields import FieldConfigPanel
from gigaxml.gui.panels.history import HistoryPanel
from gigaxml.gui.panels.preview import PreviewPanel
from gigaxml.gui.panels.results import ResultPanel
from gigaxml.gui.panels.settings import SettingsPanel
from gigaxml.gui.panels.structure import StructurePanel
from gigaxml.gui.run_report import (
    failure_from_stderr,
    left_behind,
    read_failure,
    read_outcome,
)
from gigaxml.gui.theme import stylesheet as theme_stylesheet
from gigaxml.gui.widgets import (
    ComboBox,
    EmptyState,
    PageHeader,
    ProgressCurve,
    Sidebar,
    SpinBox,
    ToastHost,
    TopBar,
)
from gigaxml.gui.widgets.window_chrome import enable_native_resize, windows_hit_test
from gigaxml.workbench.i18n import current_language, set_language, tr
from gigaxml.workbench.job_history import HistoryEntry, JobHistory
from gigaxml.workbench.recent_files import RecentFiles, default_state_dir
from gigaxml.workbench.run_state import RunState
from gigaxml.workbench.saved_configs import ConfigLibrary
from gigaxml.workbench.settings import Settings, SettingsStore

#: The file the recent-documents list lives in, under the state directory.
RECENT_FILES_NAME = "recent_files.json"
SETTINGS_FILE_NAME = "settings.json"
#: The file the job history keeps its list of directories in. **It holds no run records** --
#: see :mod:`gigaxml.workbench.job_history`; the runs themselves are the CLI's run reports, and
#: this file only remembers where to look for them and which config each was run with.
HISTORY_FILE_NAME = "job_history.json"


def about_text() -> str:
    """What the About box says.

    Built from the package's own metadata rather than typed out here. The version is the
    one the running code reports, and the homepage is the one declared in ``pyproject.toml``
    -- a second hand-written copy is a copy that drifts, which this project has paid for
    before (the installer script was the one version carrier that quietly fell behind).

    Nothing here is allowed to raise: an About box that fails to open is the exact defect
    it is meant to fix. A checkout with no installed metadata loses the homepage line and
    nothing else.

    **The homepage is not under a ``Homepage`` key.** ``pyproject.toml`` writes
    ``Homepage = "..."`` but the built metadata merges every such entry into ``Project-URL``
    as ``"Homepage, <url>"``. Reading ``.get("Homepage")`` looks right and always returns
    None; the first version of this function did exactly that.
    """
    from gigaxml import __version__

    title = escape(tr("GigaXML {} — the CLI does the work").format(__version__))
    parts = [
        f"<p style='margin:0 0 8px 0; font-size:15px;'><b>{title}</b></p>",
        "<p style='margin:0 0 4px 0;'>"
        f"{escape(tr('Version'))}: {escape(__version__)}"
        f" &nbsp;·&nbsp; {escape(tr('License'))}: MIT"
        f" &nbsp;·&nbsp; {escape(tr('Python'))}: {escape(platform.python_version())}"
        "</p>",
        "<p style='margin:0 0 6px 0;'>"
        f"{escape(tr('Desktop workbench'))}: PySide6"
        f" &nbsp;·&nbsp; {escape(tr('CLI does the work'))}"
        "</p>",
    ]
    home = _homepage()
    if home:
        # A real anchor: the About box renders this as rich text, so the homepage is a
        # link the user can click rather than a URL to copy out by hand. The visible text
        # is shortened so a long repository URL does not set the dialog's width.
        url = escape(home, quote=True)
        short = home.replace("https://", "").replace("http://", "").rstrip("/")
        if len(short) > 56:
            short = short[:26] + "…" + short[-27:]
        parts.append(f"<p style='margin:0;'><a href='{url}'>{escape(short)}</a></p>")
    return "".join(parts)


def shortcuts_text() -> str:
    """The keyboard shortcuts the Help menu lists, as grouped keycap rows."""
    key_style = (
        "display:inline-block; padding:1px 7px; margin-right:8px; border-radius:5px; "
        "border:1px solid #cfdcdc; font-family:Consolas,monospace; font-size:12px;"
    )
    groups = (
        (
            tr("Pages"),
            (
                ("Ctrl+1…8", tr("Switch pages")),
                ("Ctrl+Tab", tr("Next page")),
            ),
        ),
        (
            tr("Files"),
            (
                ("Ctrl+O", tr("Open a document")),
                ("Ctrl+S", tr("Save the config")),
                ("Ctrl+Q", tr("Quit")),
            ),
        ),
        (
            tr("Dialogs"),
            (
                ("Esc", tr("Close a dialog")),
                ("Enter", tr("Confirm the focused button")),
            ),
        ),
    )
    rows: list[str] = []
    for title, entries in groups:
        rows.append(
            "<tr><td colspan='2' style='padding:8px 0 4px 0; font-weight:600;'>"
            f"{escape(title)}</td></tr>"
        )
        for keys, label in entries:
            rows.append(
                "<tr>"
                f"<td style='padding:3px 12px 3px 0; white-space:nowrap;'>"
                f"<span style='{key_style}'>{escape(keys)}</span></td>"
                f"<td style='padding:3px 0;'>{escape(label)}</td>"
                "</tr>"
            )
    return "<table cellspacing='0' cellpadding='0'>" + "".join(rows) + "</table>"


def _homepage() -> str | None:
    """The project's homepage as the installed distribution declares it, if any.

    ``Project-URL`` may appear more than once (Homepage, Repository, ...), so this looks
    for the entry labelled ``Homepage`` rather than taking the first one. Anything the
    metadata layer does is caught: a missing or unreadable distribution is not a failure
    worth breaking the About box over.
    """
    try:
        from importlib.metadata import metadata

        entries = metadata("gigaxml").get_all("Project-URL") or []
    except Exception:
        return None
    for entry in entries:
        label, _, url = entry.partition(",")
        if label.strip().lower() == "homepage" and url.strip():
            return url.strip()
    return None


def _compact_box(
    parent: QWidget | None,
    *,
    title: str,
    text: str,
    rich: bool = False,
    width: int = 460,
) -> QMessageBox:
    """A QMessageBox with a bounded width, wrapped text and no 641px empty margin.

    Qt's default message box sizes itself to its text and icon; a long sentence or a
    table made the dialog 641 logical pixels wide with a large blank area beside the icon.
    Fixing the width to the compact range keeps the icon, text and buttons in one column.
    """
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    box.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextBrowserInteraction
        if rich
        else Qt.TextInteractionFlag.TextSelectableByMouse
    )
    box.setIconPixmap(logo_pixmap(32))
    box.setFixedWidth(width)
    label = box.findChild(QLabel, "qt_msgbox_label")
    if label is not None:
        label.setWordWrap(True)
        # QMessageBox resets its own width to its content hint when shown; pinning the
        # text column is what actually keeps the dialog in the 420-560 px band (icon and
        # margins add about 73 px beside the label).
        label.setFixedWidth(max(280, width - 73))
    return box


class MainWindow(QMainWindow):
    """The application window."""

    def __init__(self, parent: QWidget | None = None, *, state_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GigaXML")
        self.resize(1100, 720)
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)

        self._state_dir = state_dir or default_state_dir()
        self._recent = RecentFiles(self._state_dir / RECENT_FILES_NAME)
        # ⑨ 与 ⑧ 的持久化落点,和「最近文件」同一个目录、同一个注入方式.
        self._settings_store = SettingsStore(self._state_dir / SETTINGS_FILE_NAME)
        self._config_library = ConfigLibrary(self._state_dir)
        # ⑫ The history is a pointer list, not a store of runs: it remembers which
        # directories have been run into, and every number it shows is read back out of the
        # report the CLI left there.
        self._job_history = JobHistory(self._state_dir / HISTORY_FILE_NAME)
        # The language is read before anything is built, because every panel writes its
        # labels during construction and :mod:`gigaxml.workbench.i18n` has no retranslate
        # pass. `_apply_settings` handles a later change by building a new window in the
        # chosen language, since only strings built after the change would follow.
        set_language(self._settings_store.read().language)

        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self._native_resize_enabled = False
        self._tabs = QTabWidget(self)
        self._tabs.setObjectName("content_tabs")
        self._tabs.tabBar().hide()
        self._fade_page: QWidget | None = None
        self._fade_effect: QGraphicsOpacityEffect | None = None
        self._fade_animation: QPropertyAnimation | None = None
        self._documents = DocumentPanel(self._recent, self, library=self._config_library)
        self._structure = StructurePanel(self)
        self._fields = FieldConfigPanel(self, library=self._config_library)
        self._preview = PreviewPanel(self)
        self._execution = ExecutionPanel(self)
        self._results = ResultPanel(self)
        self._errors = ErrorPanel(self)
        self._batch = BatchPanel(self)
        self._history = HistoryPanel(self._job_history, self)
        self._settings = SettingsPanel(self._settings_store, self)
        # The two outcome panels live with the run rather than in tabs of their own: they
        # are about the thing that just happened in this tab, and both are empty until
        # something happens. They are mutually exclusive, and the window is what keeps them
        # so -- a run either finished, was interrupted, or failed.
        self._execute_tab = QWidget(self)
        execute_layout = QVBoxLayout(self._execute_tab)
        execute_layout.addWidget(self._execution, 1)
        execute_layout.addWidget(self._results)
        execute_layout.addWidget(self._errors)
        self._tab_icon_names = TAB_ICON_NAMES
        page_labels: list[str] = []
        for index, (panel, title) in enumerate(
            (
                (self._documents, tr("Document")),
                (self._structure, tr("Structure")),
                (self._fields, tr("Fields")),
                (self._preview, tr("Preview")),
                (self._execute_tab, tr("Execute")),
                (self._batch, tr("Batch")),
                (self._history, tr("History")),
                (self._settings, tr("Settings")),
            )
        ):
            self._tabs.addTab(panel, tab_icon(self._tab_icon_names[index]), title)
            page_labels.append(title)

        # The frameless window has one brand, in the sidebar. The top bar only carries
        # menus and the window buttons; the content stack is the same QTabWidget the
        # panels were always added to, with its tab strip hidden behind the rail.
        self._sidebar = Sidebar(page_labels, self._tab_icon_names, self)
        self._sidebar.current_changed.connect(self._tabs.setCurrentIndex)

        self._top_bar = TopBar(self)
        self._menu_bar = QMenuBar(self._top_bar)
        self._top_bar.set_menu_bar(self._menu_bar)
        self._top_bar.minimize_requested.connect(self.showMinimized)
        self._top_bar.maximize_requested.connect(self._toggle_maximized)
        self._top_bar.close_requested.connect(self._request_close)

        self._status_bar = QStatusBar(self)
        self._status_bar.setObjectName("status_bar")
        self._status_bar.setSizeGripEnabled(False)

        right = QWidget(self)
        right.setObjectName("content_column")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._top_bar)

        content = QWidget(right)
        content.setObjectName("content_area")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(16, 10, 16, 8)
        content_layout.setSpacing(0)
        content_layout.addWidget(self._tabs, 1)
        right_layout.addWidget(content, 1)
        right_layout.addWidget(self._status_bar)

        root = QWidget(self)
        root.setObjectName("window_root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._sidebar)
        root_layout.addWidget(right, 1)
        self.setCentralWidget(root)

        self._toast_host = ToastHost(self._tabs)
        self.setWindowIcon(logo_icon())
        self._tab_actions: list[QAction] = []
        self._theme_actions: dict[str, QAction] = {}
        self._language_actions: dict[str, QAction] = {}
        self._menu_icons: list[tuple[QAction, str]] = []

        self._connect_panels()
        self._tabs.currentChanged.connect(self._on_page_changed)
        # ⑨ 设置要「真的生效」:窗口一开就把存下来的偏好应用到该应用的地方.
        self._settings.settings_changed.connect(self._apply_settings)
        self._build_menus()
        self._build_status_bar()
        self._apply_settings(self._settings_store.read())

    def _connect_panels(self) -> None:
        """Introduce the panels to each other. Wired here, so none of them knows another.

        Every link below is one panel telling the window that something changed, and the
        window passing the consequence to whichever panel needs it. A panel that reached
        into another directly would be untestable on its own and would make the tabs
        order-dependent.
        """
        self._documents.document_changed.connect(self._on_document_changed)
        self._documents.save_config_requested.connect(self._fields.choose_save_path)
        self._documents.config_chosen.connect(self._on_config_chosen)
        self._fields.config_saved.connect(self._documents.refresh_configs)
        self._fields.config_saved.connect(self._on_fields_config_saved)
        self._structure.report_changed.connect(self._on_report_changed)
        self._structure.candidate_changed.connect(self._on_candidate_changed)
        self._fields.config_changed.connect(self._on_fields_changed)
        self._execution.finished.connect(self._on_run_finished)
        self._execution.started.connect(self._on_run_started)
        self._execution.start_failed.connect(self._on_run_start_failed)
        self._batch.progress_changed.connect(self._on_batch_progress)
        self._errors.action_requested.connect(self._on_error_action)
        self._results.path_copy_requested.connect(self._on_path_copy_requested)
        self._history.resume_requested.connect(self._on_history_resume)
        self._history.path_copy_requested.connect(self._on_path_copy_requested)
        self._structure.open_document_requested.connect(lambda: self._tabs.setCurrentIndex(0))
        self._structure.fields_requested.connect(self._show_fields)
        self._structure.analysis_failed.connect(self._on_structure_failed)
        self._structure.analysis_succeeded.connect(self._on_structure_succeeded)
        self._preview.fields_requested.connect(self._show_fields)
        self._execution.open_document_requested.connect(lambda: self._tabs.setCurrentIndex(0))
        self._documents.structure_requested.connect(self._on_structure_requested)

    def _on_run_start_failed(self, message: str, error_type: str) -> None:
        """A run that never started, because the config would not load.

        There is no report, but there is still a kind: the loader raised in this process,
        so the exception's class is in hand even though nothing was written down. Passing
        it through is what lets a bad namespace prefix get its own advice rather than the
        general one -- and it is dispatch by type, which is the same rule the report path
        follows. The message is the project's own, which is why it is shown verbatim.
        """
        self._results.clear()
        self._errors.show_failure(
            failure_from_stderr([message], None, error_type=error_type), [message]
        )

    def _on_run_finished(self) -> None:
        """Say what happened: it finished, it was stopped, or it failed.

        **The child's own state is what decides, and it is asked first.** The report beside
        the output belongs to whichever run last reached its end, and a run that is stopped
        never overwrites it -- so for a stopped run the report is an *earlier* run's answer.
        Reading it would report a success, or a failure of the wrong kind, for a run that
        never got that far. Measured: a successful run to ``out.csv`` followed by a killed
        run to the same path leaves the first run's report saying ``rows: 2``.

        The report is then used for what it is good at -- the kind of a failure, and the
        numbers of a success -- and the disk for the one thing no report can say: that the
        run stopped partway and left work behind.

        ★ **Criterion E lands here, and it is the one branch that is new.** A run a signal
        ended used to arrive with ``killed=False``, ``ok=False`` and a non-empty stderr, so
        it fell through to the failure branch and was shown **in the error panel** -- the
        same red treatment as a config that will not load. That contradicted the CLI's own
        reasoning, which gives an interrupted run a separate exit code precisely because
        the two "want opposite reactions from a script": an error means do not run this
        again, an interrupted run means this was going fine, pick it up. It now goes where a
        stopped run goes, with the headline saying a signal ended it rather than the user
        stopping it, so the two are visibly different and neither is dressed as an error.
        """
        run = self._execution.run_result()
        if run is None:
            return
        state = self._execution.state
        output = self._execution.output_path()
        checkpointing = self._execution.is_checkpointing()
        self._remember_run(output, checkpointing=checkpointing)
        left = left_behind(output, checkpointing=checkpointing)
        self._status_tasks.setText("")
        if state is RunState.CANCELLED:
            self._set_status_summary(tr("cancelled"), "idle")
        elif state is RunState.INTERRUPTED:
            self._set_status_summary(tr("interrupted"), "warning")
        elif state is RunState.FINISHED:
            self._set_status_summary(tr("ready"), "idle")
        else:
            self._set_status_summary(tr("failed"), "error")

        if state is RunState.CANCELLED:
            self._errors.clear()
            self._results.show_unfinished(left)
            self._toast(self._results.headline_text() or tr("cancelled"), "warning")
            return

        if state is RunState.INTERRUPTED:
            # ★ Not a failure, so the error panel is cleared rather than filled. The
            # details are not thrown away: they are in the report this run did write,
            # which the history panel reads, and the results panel says what is on disk.
            self._errors.clear()
            self._results.show_unfinished(left, interrupted=True)
            self._toast(self._results.headline_text() or tr("interrupted"), "warning")
            return

        if state is RunState.FINISHED:
            self._errors.clear()
            self._results.show_summary(read_outcome(output, checkpointing=checkpointing))
            self._toast(self._results.headline_text() or tr("finished"), "success")
            return

        # It failed. **Whether this run said anything decides where to look next**, because
        # everything on disk can belong to an earlier run: a report is only overwritten by a
        # run that reaches the end, and a stopped checkpointed run leaves a manifest that
        # nothing removes. A run that failed on its own printed to stderr, so ``warnings``
        # is non-empty and the report beside the output is this run's; a run killed from
        # outside says nothing, so a report that is there belongs to an earlier one.
        if run.warnings:
            # Whether this run wrote that report is asked, not assumed: a run refused
            # before it starts never gets to write one. ``validate_resume`` on a changed
            # source, and a second run over a directory that already holds a checkpoint,
            # both exit with words on stderr and nothing on disk -- and reading the report
            # there anyway explains this failure with an earlier run's.
            failure = None
            if self._execution.report_was_rewritten():
                failure = read_failure(output, checkpointing=checkpointing)
            if failure is None:
                failure = failure_from_stderr(
                    list(run.warnings), run.exit_code, error_type=self._unreported_kind()
                )
            self._results.clear()
            self._errors.show_failure(failure, list(run.stderr_lines))
            self._toast(tr("failed"), "error")
            return

        if left is not None:
            # It said nothing and work is on disk: stopped from outside, which the child
            # cannot report on.
            self._errors.clear()
            self._results.show_unfinished(left)
            self._toast(self._results.headline_text() or tr("cancelled"), "warning")
            return

        self._results.clear()
        self._errors.show_failure(
            failure_from_stderr(list(run.stderr_lines), run.exit_code), list(run.stderr_lines)
        )
        self._toast(tr("failed"), "error")

    def _remember_run(self, output: Path, *, checkpointing: bool) -> None:
        """Put this run's output directory into the history, and re-read the list.

        **Noted on every ending, not only on success.** A run that failed or was stopped is
        the one a user is most likely to come back to, and a history that listed successes
        only would be a list of the runs nobody needs to resume. The report beside the
        output is what says which of the two it was, and it is read from there on the next
        refresh rather than recorded here.

        The config path is remembered alongside, because ``--config`` is required and the
        report carries only a fingerprint — see
        :meth:`gigaxml.workbench.job_history.JobHistory.note`.
        """
        try:
            config = Path(self._execution.effective_config())
        except GigaXMLError:
            # A config that will not load is one of the endings this method is called from,
            # and there is nothing to remember for it: no run happened, so there is no
            # report in that directory and the row would be empty.
            return
        self._job_history.note(output, checkpointing=checkpointing, config=config)
        self._history.refresh()

    def _on_history_resume(self, entry: HistoryEntry) -> None:
        """Carry a history row into the execution panel, and go there.

        **The run is not started.** The panel is filled, the tab is brought forward and the
        user presses Start. Continuing an earlier run is a decision, and ``test_gui_resume.py``
        already pins down that this project refuses to make it on their behalf — a button
        labelled "resume" that began extracting would be the same mistake wearing a
        different widget.

        The reason a row cannot be carried across is shown in the status line rather than
        swallowed, because the two reasons a user can act on — a config that is not
        remembered, and one that is no longer on disk — need different things from them.
        """
        problem = self._execution.apply_history_entry(
            entry, config=self._job_history.config_for(entry.directory)
        )
        if problem is not None:
            self._history.refresh()
            self._tabs.setCurrentWidget(self._history)
            self._notify(problem, 10_000, "warning")
            return
        self._tabs.setCurrentWidget(self._execute_tab)
        self._notify(
            tr("Press Start to continue the run. Nothing has been extracted yet."),
            10_000,
            "info",
        )

    def _unreported_kind(self) -> str | None:
        """What kind of failure a run that wrote no report is, when anything is known.

        **Not read from the message.** The one thing worse than not classifying is
        classifying by matching the wording: it breaks the first time a message is reworded
        and looks like it still works until then. What this uses is a fact about the
        *request* instead.

        A refused ``--resume`` is the case this exists for. ``validate_resume`` runs before
        the CLI has a report to write to, so that failure arrives with nothing on disk to
        read a type from -- but the panel knows it asked to resume, and a resumed run that
        dies before writing anything is one the checkpoint refused. A missing checkpoint
        raises the same error, which is why the advice covers both.
        """
        return CheckpointError.__name__ if self._execution.is_resuming() else None

    def _on_path_copy_requested(self, path: str) -> None:
        QApplication.clipboard().setText(path)
        self._notify_copied(path)

    def _on_error_action(self, kind: str) -> None:
        """Do the thing the advice suggested. The panel does not know what any of it means.

        Every branch ends somewhere the user can see: a setting changed, a path on the
        clipboard, or a different tab. An advice button that only re-worded the message
        would be decoration.
        """
        if kind == KIND_QUARANTINE:
            self._execution.set_on_error("quarantine")
            self._tabs.setCurrentWidget(self._execute_tab)
            self._notify(tr("on_error set to quarantine"), 5000, "success")
            return
        if kind == KIND_FREE_TARGET:
            failure = self._errors.failure()
            target = failure.partial_path if failure is not None else None
            if target is not None:
                QApplication.clipboard().setText(str(target))
                self._notify_copied(str(target))
            return
        if kind == KIND_NAMESPACES:
            self._tabs.setCurrentWidget(self._structure)
            # The panel is empty until the document has been analysed, and the advice says
            # the prefixes are listed there. Saying which of the two states the user has
            # landed in is the difference between arriving somewhere and arriving at
            # nothing -- the panel itself cannot tell them, because an unanalysed document
            # and a document with no namespaces look the same on screen.
            if self._structure.report() is None:
                self._notify(
                    tr("press Analyse on this tab to see what the document declares"),
                    8000,
                    "info",
                )
            else:
                self._notify(tr("the document's namespaces are listed here"), 5000, "info")
            return
        if kind == KIND_CHECK_CONFIG:
            self._tabs.setCurrentWidget(self._fields)
            self._notify(tr("the config is in the Fields tab"), 5000, "info")
            return
        if kind == KIND_CHECKPOINT:
            # The checkpoint lives inside the output directory, so the directory is the
            # path worth having: it is what has to be pointed at the right source, or
            # emptied to start over. **Copied, not removed.** Starting over means throwing
            # away parts the user may have spent an hour on, and that is theirs to decide
            # with the path in hand rather than something this window does for them.
            directory = self._execution.output_path()
            QApplication.clipboard().setText(str(directory))
            self._notify_copied(str(directory))
            return
        if kind == KIND_INTERRUPTED:
            # Go where the run can be picked up, and re-read first: the report that named
            # it may have been written by a terminal rather than by this window, and a
            # history that is a moment stale would not show the row the advice is about.
            # The button does not start anything -- the Resume button on that row fills the
            # execution panel, and the user still presses Start.
            self._history.refresh()
            self._tabs.setCurrentWidget(self._history)
            self._notify(
                tr("this run is listed here; Resume fills the panel, Start does the work"),
                8000,
                "info",
            )

    def _on_config_chosen(self, path: str) -> None:
        """Load a config picked from the document page and go to Execute."""
        self._execution.set_config(path)
        self._tabs.setCurrentWidget(self._execute_tab)
        self._notify(tr("config loaded: {}").format(path), 5000, "info")

    def _show_fields(self) -> None:
        self._tabs.setCurrentWidget(self._fields)

    def _on_structure_requested(self) -> None:
        self._tabs.setCurrentWidget(self._structure)
        if self._structure.document() is not None and self._structure.report() is None:
            self._structure.analyze()

    def _on_structure_failed(self, message: str) -> None:
        self._documents.note_parse_failure(message)
        path = self._documents.current_document()
        if path is not None:
            self._notify(
                tr("parse check failed: {} — metadata read, see Structure for details").format(
                    path
                ),
                7000,
                "error",
                action_text=tr("View structure"),
                action_callback=lambda: self._tabs.setCurrentWidget(self._structure),
            )

    def _on_structure_succeeded(self) -> None:
        self._documents.note_parse_valid()

    def _on_document_changed(self, path: str) -> None:
        self._structure.set_document(path)
        self._preview.set_source(path)
        self._fields.set_source(path)
        self._fields.set_report(None)
        self._fields.set_candidate(None, None)
        self._fields.clear_generated_config()
        self._execution.set_source(path)
        self._execution.set_report(None)
        self._notify(
            tr("metadata read: {} — run Analyse to verify").format(path),
            5000,
            "success",
            action_text=tr("Run analysis") + " →",
            action_callback=self._on_structure_requested,
        )

    def _on_candidate_changed(self, candidate: object) -> None:
        """Pass the candidate, and its number in the report, to the field panel.

        The number is not the row the user clicked. The candidate table sorts itself, so
        the view row and the report index are different numbers -- and it is the report
        index, 1-based, that the renderer takes.
        """
        self._fields.set_candidate(candidate, self._structure.selected_candidate_index())
        if candidate is not None:
            self._execution.set_record_path(getattr(candidate, "path", None))

    def _on_report_changed(self) -> None:
        """Give the panels what the analysis found: namespaces, paths and the report.

        The namespaces matter because a field path is resolved against them, and the path
        list is what the path boxes complete against. The execution panel reads its total
        from the same report instead of starting another ``inspect`` child.
        """
        report = self._structure.report()
        if report is None:
            return
        self._fields.set_report(report)
        self._fields.set_namespaces(report.namespaces)
        self._fields.set_path_choices(tuple(entry.path for entry in report.paths))
        self._execution.set_report(report)
        self._documents.note_parse_valid()

    def _on_fields_changed(self) -> None:
        """Hand the preview and execution panels the config the project accepted.

        A mapping the CLI would reject is not passed on: the preview would then fail with
        a message the user has already been shown, which reads as the preview being broken
        rather than the config being wrong. The execution panel follows the generated
        config file until the user explicitly chooses one of their own.
        """
        self._preview.set_config(self._fields.valid_config_dict())
        self._execution.follow_config(self._fields.generated_config_path())

    def _on_fields_config_saved(self) -> None:
        """A config the user saved is the one the execution panel should run.

        Until then the execution panel follows the generated temp config, which is not a
        path the user chose and may not outlive the session. Saving gives them a file of
        their own; pointing the execution panel at it keeps the path on screen and in the
        history one that is still there tomorrow.
        """
        saved = self._fields.saved_config_path()
        if saved is not None and saved.is_file():
            self._execution.set_config(saved)
            self._notify(tr("config saved: {}").format(saved), 5000, "success")

    def _menu_action(
        self,
        menu: QMenu,
        icon_name: str,
        text: str,
        *,
        checkable: bool = False,
        shortcut: QKeySequence | QKeySequence.StandardKey | None = None,
    ) -> QAction:
        action = QAction(menu_icon(icon_name), text, self)
        if shortcut is not None:
            action.setShortcut(shortcut)
        action.setCheckable(checkable)
        menu.addAction(action)
        self._menu_icons.append((action, icon_name))
        return action

    def _build_menus(self) -> None:
        self._menu_icons = []
        file_menu = self.menuBar().addMenu(tr("&File"))

        open_action = self._menu_action(
            file_menu,
            "open",
            tr("&Open document…"),
            shortcut=QKeySequence.StandardKey.Open,
        )
        open_action.triggered.connect(self._documents.choose_document)

        save_action = self._menu_action(
            file_menu,
            "save",
            tr("&Save config…"),
            shortcut=QKeySequence.StandardKey.Save,
        )
        save_action.triggered.connect(self._fields.choose_save_path)

        quit_action = self._menu_action(
            file_menu, "quit", tr("&Quit"), shortcut=QKeySequence("Ctrl+Q")
        )
        quit_action.triggered.connect(self.close)

        file_menu.addSeparator()
        theme_menu = file_menu.addMenu(menu_icon("sun"), tr("Theme"))
        self._theme_actions = {}
        for value, label, icon_name in (
            ("system", "Follow the system", "monitor"),
            ("light", "Light", "sun"),
            ("dark", "Dark", "moon"),
        ):
            action = self._menu_action(theme_menu, icon_name, tr(label), checkable=True)
            action.triggered.connect(
                lambda _checked=False, choice=value: self._settings.set_theme(choice)
            )
            self._theme_actions[value] = action

        language_menu = file_menu.addMenu(menu_icon("language"), tr("Language"))
        self._language_actions = {}
        for value, label in (("en", "English"), ("zh", "中文")):
            action = self._menu_action(language_menu, "language", label, checkable=True)
            action.triggered.connect(
                lambda _checked=False, choice=value: self._settings.set_language(choice)
            )
            self._language_actions[value] = action

        view_menu = self.menuBar().addMenu(tr("&View"))
        self._tab_actions = []
        for index, name in enumerate(self._tab_icon_names):
            action = self._menu_action(
                view_menu,
                name,
                self._tabs.tabText(index),
                shortcut=QKeySequence(f"Ctrl+{index + 1}"),
            )
            action.triggered.connect(
                lambda _checked=False, page=index: self._tabs.setCurrentIndex(page)
            )
            self._tab_actions.append(action)

        help_menu = self.menuBar().addMenu(tr("&Help"))
        shortcuts = self._menu_action(help_menu, "help", tr("Keyboard shortcuts"))
        shortcuts.triggered.connect(self._show_shortcuts)
        about = self._menu_action(help_menu, "info", tr("&About"))
        about.triggered.connect(self._show_about)

    def _build_status_bar(self) -> None:
        from gigaxml import __version__

        bar = self.statusBar()
        self._status_dot = QLabel("●", self)
        self._status_dot.setObjectName("status_dot")
        self._status_dot.setProperty("state", "idle")
        self._status_summary = QLabel(tr("ready"), self)
        self._status_summary.setObjectName("status_summary")
        bar.addWidget(self._status_dot)
        bar.addWidget(self._status_summary)
        self._status_tasks = QLabel("", self)
        self._status_tasks.setObjectName("status_tasks")
        bar.addPermanentWidget(self._status_tasks)
        self._status_version = QLabel(f"v{__version__}", self)
        self._status_version.setObjectName("status_version")
        bar.addPermanentWidget(self._status_version)

    def _set_status_summary(self, text: str, state: str = "idle") -> None:
        self._status_summary.setText(text)
        self._status_dot.setProperty("state", state)
        self._status_dot.style().unpolish(self._status_dot)
        self._status_dot.style().polish(self._status_dot)

    def _on_run_started(self) -> None:
        self._set_status_summary(tr("running"), "running")
        self._status_tasks.setText(tr("background tasks: {}").format(1))

    def _on_batch_progress(self, finished: int, total: int) -> None:
        del finished, total
        if self._batch.is_running():
            self._status_tasks.setText(tr("background tasks: {}").format(1))
        else:
            self._status_tasks.setText("")

    def _notify(
        self,
        message: str,
        timeout: int = 5000,
        state: str = "info",
        *,
        title: str | None = None,
        body: str | None = None,
        hint: str | None = None,
        action_text: str | None = None,
        action_callback: Callable[[], None] | None = None,
    ) -> None:
        self.statusBar().showMessage(message, timeout)
        if state == "error":
            self._toast_host.dismiss_non_errors()
        self._toast_host.show_toast(
            message,
            state=state,
            duration_ms=timeout,
            title=title,
            body=body,
            hint=hint,
            action_text=action_text,
            action_callback=action_callback,
        )

    def _notify_copied(self, value: str) -> None:
        self._notify(
            tr("copied {}").format(value),
            5000,
            "info",
            title=tr("Copied"),
            body=value,
        )

    def _toast(self, message: str, state: str = "success") -> None:
        if state == "error":
            self._toast_host.dismiss_non_errors()
        self._toast_host.show_toast(message, state=state)

    def _on_page_changed(self, index: int) -> None:
        self._sidebar.set_current(index)
        self._fade_in(index)

    def _fade_in(self, index: int) -> None:
        page = self._tabs.widget(index)
        if page is None:
            return
        self._finish_fade()
        effect = QGraphicsOpacityEffect(page)
        effect.setOpacity(0.0)
        page.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(180)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(self._finish_fade)
        self._fade_page = page
        self._fade_effect = effect
        self._fade_animation = animation
        animation.start()

    def _finish_fade(self) -> None:
        animation = self._fade_animation
        self._fade_animation = None
        if animation is not None:
            animation.stop()
        page = self._fade_page
        self._fade_page = None
        self._fade_effect = None
        if page is not None:
            page.setGraphicsEffect(None)

    def _show_shortcuts(self) -> None:
        box = _compact_box(
            self,
            title=tr("Keyboard shortcuts"),
            text=shortcuts_text(),
            rich=True,
            width=500,
        )
        close = box.addButton(tr("Close"), QMessageBox.ButtonRole.RejectRole)
        close.setProperty("kind", "primary")
        box.setDefaultButton(close)
        box.setEscapeButton(close)
        close.setFocus()
        box.exec()

    def _show_about(self) -> None:
        """Answer a question the user asked, somewhere they will actually look.

        This used to write a line to the status bar with a five second timeout. Every
        other status message in the window is a *transient* note about something that just
        happened and that the user can see for themselves -- a file opened, a path copied.
        A menu item called "About" is not that: the user asked for information and expects
        a panel to stay until they dismiss it. Five seconds in the corner reads as the menu
        item being broken, which is how it was reported.

        The text is built by ``about_text`` so that a test can assert what it says without
        opening a modal dialog and blocking there.
        """
        box = _compact_box(
            self,
            title=tr("About GigaXML"),
            text=about_text(),
            rich=True,
            width=500,
        )
        home = _homepage()
        if home:
            copy_link = box.addButton(tr("Copy link"), QMessageBox.ButtonRole.ActionRole)
            copy_link.setProperty("kind", "secondary")
            copy_link.clicked.connect(lambda: QApplication.clipboard().setText(home))
        close = box.addButton(tr("Close"), QMessageBox.ButtonRole.RejectRole)
        close.setProperty("kind", "primary")
        box.setDefaultButton(close)
        box.setEscapeButton(close)
        close.setFocus()
        box.exec()

    # -- dropping on the window --------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt naming)
        """Hand the drag to the document panel, which decides what it will take."""
        self._documents.dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 (Qt naming)
        """As above. One implementation, reached from two widgets."""
        self._documents.dropEvent(event)

    # -- preferences -----------------------------------------------------

    def _apply_settings(self, settings: Settings) -> None:
        """Put the stored preferences where they are actually used.

        A preferences panel that writes a file and changes nothing is a panel that lies,
        so this is the part that makes ⑨ real: the combo boxes on the execution panel get
        the stored format and error policy, and the batch size is what the next run asks
        the CLI for. A language change cannot be applied to widgets already built, so it
        rebuilds the window instead.
        """
        if settings.language != current_language():
            self._switch_language()
            return
        self._execution.apply_defaults(
            output_format=settings.format,
            on_error=settings.on_error,
            batch_size=settings.batch_size,
        )
        for value, action in self._theme_actions.items():
            action.setChecked(value == settings.theme)
        for value, action in self._language_actions.items():
            action.setChecked(value == settings.language)
        self._apply_theme(settings.theme)

    def _has_running_work(self) -> bool:
        """Whether any panel holds a child process that a rebuild would stop."""
        return (
            self._execution.is_running()
            or self._preview.is_running()
            or self._structure.is_running()
            or self._batch.is_running()
            or self._fields.is_regenerating()
        )

    def _confirm_switch_during_run(self) -> bool:
        """Ask before a language switch stops work that is still running."""
        box = _compact_box(
            self,
            title=tr("Switch language"),
            text=tr(
                "A task is still running. Switching language will stop it and reload the window."
            ),
            width=460,
        )
        switch = box.addButton(tr("Switch anyway"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        _style_as_danger(switch)
        cancel.setProperty("kind", "primary")
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        cancel.setFocus()
        box.exec()
        return box.clickedButton() is switch

    def _capture_state(self) -> dict[str, object]:
        """Everything the panels hold that a rebuilt window should get back.

        A language switch rebuilds the window because every label was written once at
        build time; losing the opened document, the field table, the preview or the
        execution form along with the labels was never part of that trade.
        """
        return {
            "document": self._documents.current_document(),
            "tab": self._tabs.currentIndex(),
            "report": self._structure.report(),
            "candidate_index": self._structure.selected_candidate_index(),
            "fields": self._fields.snapshot_state(),
            "preview": {
                "source": self._preview.source(),
                "config": self._preview.config(),
                "limit": self._preview.limit(),
                "sampled": self._preview.sampled(),
            },
            "execution": self._execution.snapshot_state(),
            "batch": self._batch.snapshot_state(),
            "results": {
                "outcome": self._results.outcome(),
                "unfinished": self._results.left(),
                "interrupted": self._results.is_interrupted(),
                "is_unfinished": self._results.is_unfinished(),
            },
            "error": {
                "failure": self._errors.failure(),
                "stderr": self._errors.stderr_text(),
            },
        }

    def _restore_state(self, state: dict[str, object]) -> None:
        """Put a state taken by :meth:`_capture_state` back into this (new) window."""
        document = state.get("document")
        if isinstance(document, Path):
            self._documents.restore_document(document)
            self._structure.set_document(document)
            self._preview.set_source(document)
            self._fields.set_source(document)
            self._execution.set_source(document)
        report = state.get("report")
        if report is not None:
            self._structure.restore_report(report)
            candidate_index = state.get("candidate_index")
            if isinstance(candidate_index, int):
                self._structure.select_report_index(candidate_index)
        fields_state = state.get("fields")
        if isinstance(fields_state, dict):
            self._fields.restore_state(fields_state)
        preview_state = state.get("preview")
        if isinstance(preview_state, dict):
            source = preview_state.get("source")
            if isinstance(source, Path):
                self._preview.set_source(source)
            config = preview_state.get("config")
            if isinstance(config, dict):
                self._preview.set_config(config)
            limit = preview_state.get("limit")
            if isinstance(limit, int) and not isinstance(limit, bool):
                self._preview.set_limit(limit)
            sampled = preview_state.get("sampled")
            if sampled is not None:
                self._preview.restore_sample(sampled)  # type: ignore[arg-type]
        execution_state = state.get("execution")
        if isinstance(execution_state, dict):
            self._execution.restore_state(execution_state)
        batch_state = state.get("batch")
        if isinstance(batch_state, dict):
            self._batch.restore_state(batch_state)
        results_state = state.get("results")
        if isinstance(results_state, dict):
            if results_state.get("is_unfinished"):
                self._results.show_unfinished(
                    results_state.get("unfinished"),  # type: ignore[arg-type]
                    interrupted=bool(results_state.get("interrupted")),
                )
            elif results_state.get("outcome") is not None:
                self._results.show_summary(results_state.get("outcome"))  # type: ignore[arg-type]
        error_state = state.get("error")
        if isinstance(error_state, dict) and error_state.get("failure") is not None:
            stderr = str(error_state.get("stderr") or "")
            self._errors.show_failure(
                error_state["failure"],  # type: ignore[arg-type]
                stderr.splitlines(),
            )

    def _switch_language(self) -> None:
        """Build a fresh window in the newly chosen language and close this one.

        Every panel renders its text once, when it is built, so a complete switch is a new
        window. The replacement gets this window's geometry, current tab and work state --
        the opened document, its analysis, the field table, the preview sample and the
        execution form -- so switching language does not throw away what the user was
        doing. A child still running cannot be carried across; that is asked about first.
        """
        if self._has_running_work() and not self._confirm_switch_during_run():
            # The settings panel already stored the new language; put it back so the
            # stored choice matches the interface the user is still looking at.
            self._settings.set_language(current_language())
            return
        state = self._capture_state()
        replacement = MainWindow(state_dir=self._state_dir)
        replacement.restoreGeometry(self.saveGeometry())
        replacement._restore_state(state)
        index = state.get("tab")
        if isinstance(index, int) and 0 <= index < replacement._tabs.count():
            replacement._tabs.setCurrentIndex(index)
        replacement.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        _LIVE_WINDOWS.append(replacement)
        replacement.destroyed.connect(lambda _obj=None, window=replacement: _forget_window(window))
        replacement.show()
        self.close()

    def _apply_theme(self, theme: str) -> None:
        """Apply the GigaXML style sheet in the chosen light or dark palette.

        ``system`` is the default: it asks the platform which colour scheme it is in and
        paints the matching GigaXML palette. The application style sheet is what carries
        the C1/C4 look (cool canvas, hairline cards, teal accent), so it is applied for
        every choice rather than only the explicit ones.
        """
        app = QApplication.instance()
        if app is None:
            return
        dark = theme == "dark"
        if theme == "system":
            try:
                scheme = app.styleHints().colorScheme()
                if scheme == Qt.ColorScheme.Dark:
                    dark = True
                elif scheme == Qt.ColorScheme.Light:
                    dark = False
                else:
                    dark = app.palette().window().color().lightness() < 128
            except (AttributeError, RuntimeError):
                dark = False
        elif hasattr(app, "setStyle") and hasattr(app, "styleHints"):
            with contextlib.suppress(AttributeError, RuntimeError):
                # An older Qt without ColorScheme, or one that will not let us switch.
                # The style sheet below still carries the palette, so carry on.
                app.styleHints().setColorScheme(
                    Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light
                )
        if hasattr(app, "setStyleSheet"):
            sheet = theme_stylesheet(dark)
            if app.styleSheet() != sheet:
                app.setStyleSheet(sheet)
        self._apply_tab_icons(dark)
        for action, icon_name in self._menu_icons:
            action.setIcon(menu_icon(icon_name, dark=dark))
        self._sidebar.set_dark(dark)
        self._toast_host.set_dark(dark)
        for header in self.findChildren(PageHeader):
            header.set_dark(dark)
        for curve in self.findChildren(ProgressCurve):
            curve.set_dark(dark)
        for empty in self.findChildren(EmptyState):
            empty.set_dark(dark)
        for panel in self.findChildren(HistoryPanel):
            panel.set_dark(dark)
        for spin in self.findChildren(SpinBox):
            spin.set_dark(dark)
        for combo in self.findChildren(ComboBox):
            combo.set_dark(dark)

    def _apply_tab_icons(self, dark: bool) -> None:
        for index, name in enumerate(self._tab_icon_names):
            if index < self._tabs.count():
                self._tabs.setTabIcon(index, tab_icon(name, dark=dark))
            if index < len(self._tab_actions):
                self._tab_actions[index].setIcon(tab_icon(name, dark=dark))

    def settings_store(self) -> SettingsStore:
        """Where the preferences live. Exposed so a test can point them somewhere else."""
        return self._settings_store

    def config_library(self) -> ConfigLibrary:
        """The saved-configuration library. Exposed for the same reason."""
        return self._config_library

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        """Let the panels give up what is not the user's to clean up.

        Qt does not deliver ``closeEvent`` to a child widget: closing the window hides and
        destroys the panels rather than closing them. Without this, a temporary config the
        execution panel wrote would outlive the window that needed it -- **and so would
        every panel's child process and its run directory.** Measured: only the execution
        panel used to be shut down here, so the preview and structure panels left their
        children running and their directories behind, one ``run-report.json`` per abandoned
        run, with the reader threads of those children still alive afterwards.

        A click on the title-bar close button arrives as a spontaneous event and asks
        whether to minimise the window or close it; programmatic closes (Ctrl+Q, tests,
        Qt teardown) are not spontaneous and keep closing straight away.
        """
        if event.spontaneous():
            choice = self._ask_close_action()
            if choice == "minimize":
                event.ignore()
                self.showMinimized()
                return
            if choice != "close":
                event.ignore()
                return
        self._finish_fade()
        self._toast_host.clear()
        self._execution.shutdown()
        self._preview.shutdown()
        self._structure.shutdown()
        self._fields.shutdown()
        self._batch.shutdown()
        self._settings.shutdown()
        super().closeEvent(event)

    def _ask_close_action(self) -> str:
        """What the title-bar close button should do: minimise, close, or stay open."""
        box = _compact_box(
            self,
            title=tr("Close GigaXML"),
            text=tr("Minimize to the taskbar, or close GigaXML?"),
            width=460,
        )
        # Minimize is the accept role so it is laid out first (Minimize / Close / Cancel)
        # on Windows, where role ordering decides the visual order; Close keeps the
        # destructive role and an outline danger treatment, and Cancel stays the escape
        # button and the default focus because it is the safe choice.
        minimize = box.addButton(tr("Minimize"), QMessageBox.ButtonRole.AcceptRole)
        close = box.addButton(tr("Close"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        minimize.setProperty("kind", "primary")
        _style_as_danger(close)
        cancel.setProperty("kind", "secondary")
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        cancel.setFocus()
        box.exec()
        clicked = box.clickedButton()
        if clicked is minimize:
            return "minimize"
        if clicked is close:
            return "close"
        return "cancel"

    # -- accessors used by tests and by later substeps ---------------------

    def document_panel(self) -> DocumentPanel:
        return self._documents

    def structure_panel(self) -> StructurePanel:
        return self._structure

    def field_panel(self) -> FieldConfigPanel:
        return self._fields

    def preview_panel(self) -> PreviewPanel:
        return self._preview

    def execution_panel(self) -> ExecutionPanel:
        return self._execution

    def error_panel(self) -> ErrorPanel:
        return self._errors

    def result_panel(self) -> ResultPanel:
        return self._results

    def history_panel(self) -> HistoryPanel:
        return self._history

    def job_history(self) -> JobHistory:
        return self._job_history

    def tabs(self) -> QTabWidget:
        return self._tabs

    def sidebar(self) -> Sidebar:
        return self._sidebar

    def top_bar(self) -> TopBar:
        return self._top_bar

    def menuBar(self) -> QMenuBar:  # noqa: N802 (Qt naming)
        return self._menu_bar

    def statusBar(self) -> QStatusBar:  # noqa: N802 (Qt naming)
        return self._status_bar

    def _toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _request_close(self) -> None:
        """The custom close button asks the same question the system close box did."""
        choice = self._ask_close_action()
        if choice == "minimize":
            self.showMinimized()
        elif choice == "close":
            self.close()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        if not self._native_resize_enabled:
            self._native_resize_enabled = enable_native_resize(self)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        if event.type() == QEvent.Type.WindowStateChange:
            self._top_bar.set_maximized(self.isMaximized())
        super().changeEvent(event)

    def nativeEvent(self, event_type: object, message: object) -> tuple[bool, int]:  # noqa: N802 (Qt naming)
        """Give a frameless window its resize borders back on Windows.

        ``FramelessWindowHint`` removes the system frame, including the resize margins.
        Answering ``WM_NCHITTEST`` here keeps edge dragging and the resize cursor without
        painting a native title bar back.
        """
        if sys.platform == "win32" and not self.isMaximized():
            try:
                if bytes(event_type) == b"windows_generic_MSG":
                    import ctypes
                    from ctypes import wintypes

                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0084:  # WM_NCHITTEST
                        x = ctypes.c_short(msg.lParam & 0xFFFF).value
                        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                        ratio = self.devicePixelRatioF() or 1.0
                        point = self.mapFromGlobal(QPoint(round(x / ratio), round(y / ratio)))
                        code = windows_hit_test(point.x(), point.y(), self.width(), self.height())
                        if code is not None:
                            return True, code
            except Exception:
                pass
        return super().nativeEvent(event_type, message)  # type: ignore[arg-type]


def placeholder(title: str) -> QLabel:
    """A label for a tab that is not built yet, so the window says so rather than lying."""
    return QLabel(tr("{}: not built yet").format(title))


#: Windows built by a language switch. Qt shows a parentless window, but PySide drops a
#: widget once no Python reference remains, so the replacement is held until destroyed.
_LIVE_WINDOWS: list[MainWindow] = []


def _style_as_danger(button: QPushButton) -> None:
    """Mark a dialog button as the destructive choice and re-polish it.

    A dynamic property set after the widget exists does not re-match the style sheet on
    its own: the button keeps the plain outline look until it is unpolished and polished.
    """
    button.setProperty("kind", "danger")
    style = button.style()
    if style is not None:
        style.unpolish(button)
        style.polish(button)


def _forget_window(window: MainWindow) -> None:
    if window in _LIVE_WINDOWS:
        _LIVE_WINDOWS.remove(window)


__all__ = ["RECENT_FILES_NAME", "MainWindow", "placeholder", "shortcuts_text"]
