"""The batch panel's hard constraint: batch must not mean one process doing many files.

Three things are checked here, all of them about scheduling rather than extraction: each
job in the queue gets its own ``CliProcess`` and no argument list ever names more than one
document, ``shutdown()`` is idempotent, and ``shutdown()`` collects both the child and the
timer.
"""

from __future__ import annotations

import pathlib
from typing import ClassVar

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from gigaxml.gui.batch_queue import JobState
from gigaxml.gui.cli_process import RunResult
from gigaxml.gui.panels.batch import BatchPanel
from gigaxml.gui.run_state import RunState, RunStateMachine
from gigaxml.gui.settings import FORMATS


class _FakeProcess:
    """A stand-in for ``CliProcess``: counts what it was built with, and reports success.

    Reporting success immediately is the point. The real class calls back from a reader
    thread, and what this test is after is scheduling -- when the next job gets its
    process -- not extraction.

    **M9 added :attr:`state`, and it is a contract rather than a convenience.** The panel
    asks its child where the run is instead of holding a ``_finished`` flag beside it, so a
    stand-in that does not answer is not a simpler stand-in -- it is an incomplete one, and
    the first version of this class raised ``AttributeError`` from the panel's own
    ``_drain``. It drives the project's real :class:`~gigaxml.gui.run_state.RunStateMachine`
    rather than returning a constant, so a fake and the thing it stands in for cannot
    disagree about what a successful run looks like. **No assertion in this file changed**;
    the helper grew the method the panel now calls.
    """

    built: ClassVar[list[list[str]]] = []

    def __init__(self, args: list[str], **kwargs: object) -> None:
        self.args = args
        self.killed = False
        self._on_finished = kwargs.get("on_finished")
        self._machine = RunStateMachine()
        type(self).built.append(list(args))

    @property
    def state(self) -> RunState:
        return self._machine.state

    def start(self) -> None:
        self._machine.move_to(RunState.STARTING)
        self._machine.move_to(RunState.RUNNING)
        if self._on_finished is not None:
            self._on_finished(RunResult(exit_code=0))
        self._machine.move_to(RunState.FINISHED)

    def kill(self) -> None:
        self.killed = True
        if self._machine.may_become(RunState.CANCELLING):
            self._machine.move_to(RunState.CANCELLING)
            self._machine.move_to(RunState.CANCELLED)


@pytest.fixture(autouse=True)
def _reset() -> None:
    _FakeProcess.built = []


def _panel(monkeypatch: pytest.MonkeyPatch, qtbot) -> BatchPanel:  # noqa: ANN001
    panel = BatchPanel()
    qtbot.addWidget(panel)
    monkeypatch.setattr("gigaxml.gui.panels.batch.CliProcess", _FakeProcess)
    return panel


def test_each_job_gets_its_own_process(monkeypatch: pytest.MonkeyPatch, qtbot) -> None:  # noqa: ANN001
    """Three documents, three processes.

    A queue that handed the CLI all three at once would hold three documents' records in
    memory at the same time, which is the thing this project exists not to do.
    """
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    panel.add_documents(["/tmp/a.xml", "/tmp/b.xml", "/tmp/c.xml"])

    for _ in range(3):
        panel._start_next()
        panel._drain()

    assert len(_FakeProcess.built) == 3


def test_no_invocation_names_two_documents(monkeypatch: pytest.MonkeyPatch, qtbot) -> None:  # noqa: ANN001
    """Stronger still: no argument list ever carries more than one source document."""
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    panel.add_documents(["/tmp/a.xml", "/tmp/b.xml"])

    panel._start_next()
    panel._drain()
    panel._start_next()

    assert len(_FakeProcess.built) == 2
    for args in _FakeProcess.built:
        assert len([item for item in args if item.endswith(".xml")]) == 1, args


def test_shutdown_is_idempotent(monkeypatch: pytest.MonkeyPatch, qtbot) -> None:  # noqa: ANN001
    """The panel contract the twenty-eight round quality line was spent on."""
    panel = _panel(monkeypatch, qtbot)
    panel.shutdown()
    assert panel._shut_down is True
    # A second call must not raise, and must not touch what the first one freed.
    panel.shutdown()
    assert panel._shut_down is True


def test_shutdown_kills_the_child(monkeypatch: pytest.MonkeyPatch, qtbot) -> None:  # noqa: ANN001
    """A child left running outlives the window that started it."""
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    panel.add_documents(["/tmp/a.xml"])
    panel._start_next()
    child = panel._process
    assert child is not None

    panel.shutdown()
    assert child.killed is True
    assert panel._process is None


def test_shutdown_stops_the_timer(monkeypatch: pytest.MonkeyPatch, qtbot) -> None:  # noqa: ANN001
    """A timer left running fires into a panel nobody is looking at."""
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    panel.add_documents(["/tmp/a.xml"])
    panel._start_next()
    assert panel._pump.isActive() is True

    panel.shutdown()
    assert panel._pump.isActive() is False


@pytest.mark.parametrize("fmt", list(FORMATS))
def test_the_output_suffix_matches_the_chosen_format(
    monkeypatch: pytest.MonkeyPatch,
    qtbot,  # noqa: ANN001 -- pytest-qt's fixture
    fmt: str,
) -> None:
    """`-o` and `--format` have to agree, for every format the combo offers.

    **This is the same root cause as the bug this panel shipped with.** A run failed because
    ``-o`` named a path the writer could not use, and a run will fail the same way if ``-o``
    says ``rows.csv`` while ``--format`` says ``jsonl`` -- the CLI is explicit about the pair
    and says nothing a user could act on. The extension used to be a bare ``[]`` lookup into a
    hand-written dict, which turned "somebody added a format and forgot this file" into a
    ``KeyError`` on a user's machine instead of a test failure.
    """
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    panel._format.setCurrentText(fmt)

    args = panel.build_args(pathlib.Path("/tmp/a.xml"), pathlib.Path("/tmp/out/a-out"))

    output_flag = args[args.index("-o") + 1]
    format_flag = args[args.index("--format") + 1]
    assert format_flag == fmt
    assert output_flag.endswith(f"rows.{fmt}"), (
        f"format {fmt!r} writes to {output_flag!r}, which does not match"
    )


def test_every_format_in_the_settings_has_a_suffix() -> None:
    """The combo, the suffix table and the settings file cannot disagree.

    One test for the coupling rather than three: what matters is that adding a format to
    ``FORMATS`` reaches both the combo and ``_SUFFIXES`` without a second edit anywhere.
    """
    from gigaxml.gui.panels.batch import _SUFFIXES

    assert set(_SUFFIXES) == set(FORMATS), (
        f"the suffix table has {sorted(_SUFFIXES)} but the formats are {sorted(FORMATS)}"
    )
    for fmt in FORMATS:
        assert _SUFFIXES[fmt] == f".{fmt}"


def test_an_unknown_format_does_not_crash_build_args(
    monkeypatch: pytest.MonkeyPatch,
    qtbot,  # noqa: ANN001
) -> None:
    """A format with no suffix mapping falls back rather than raising ``KeyError``.

    Reachable from a preferences file written by a newer version of the application, so the
    value that lands here is not necessarily one this build knows about. Failing the run
    with a traceback would be the wrong answer; producing a ``.csv`` name is a defined one.
    """
    panel = _panel(monkeypatch, qtbot)
    panel._output.setText("/tmp/out")
    # A combo whose selection is not a known format -- the state after such a file is read.
    panel._format.addItem("parquetish")
    panel._format.setCurrentText("parquetish")

    args = panel.build_args(pathlib.Path("/tmp/a.xml"), pathlib.Path("/tmp/out/a-out"))
    assert args[args.index("-o") + 1].endswith("rows.csv")


# --- the queue's validation and controls -------------------------------------


def _ready_files(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    source = tmp_path / "a.xml"
    source.write_text("<root><item><id>1</id></item></root>", encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text("record: /root/item\nfields:\n  id:\n    path: id\n", encoding="utf-8")
    return source, config


def test_starting_an_empty_queue_explains_and_does_nothing(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot
) -> None:
    panel = _panel(monkeypatch, qtbot)
    assert panel._start.isEnabled() is False, "an empty queue has nothing to start"

    panel.start()

    assert _FakeProcess.built == []
    assert "Add at least one document" in panel.message_text()


def test_starting_without_a_config_or_output_says_which_is_missing(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    source, config = _ready_files(tmp_path)
    panel.add_documents([source])

    panel.start()
    assert "config" in panel.message_text().lower()
    assert _FakeProcess.built == []

    panel._config.setText(str(config))
    panel.start()
    assert "output directory" in panel.message_text().lower()
    assert _FakeProcess.built == []


def test_a_missing_source_is_skipped_with_a_reason(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    _source, config = _ready_files(tmp_path)
    panel._config.setText(str(config))
    panel._output.setText(str(tmp_path / "out"))
    panel.add_documents([tmp_path / "gone.xml"])

    panel.start()

    assert _FakeProcess.built == []
    job = panel.queue().jobs[0]
    assert job.state.value == "skipped"
    assert "source not found" in job.detail
    assert "None of the queued documents exist" in panel.message_text()


def test_the_output_directory_is_resolved_when_the_queue_starts(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    source, config = _ready_files(tmp_path)
    first = tmp_path / "first"
    second = tmp_path / "second"
    panel._output.setText(str(first))
    panel.add_documents([source])

    panel._output.setText(str(second))
    assert panel.queue().jobs[0].output == second / f"{source.stem}-out"

    panel._config.setText(str(config))
    panel.start()
    panel._drain()

    args = _FakeProcess.built[0]
    assert args[args.index("-o") + 1].startswith(str(second))


def test_adding_without_an_output_directory_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    source = tmp_path / "nevercreated.xml"
    source.write_text("<root/>", encoding="utf-8")
    assert panel._output.text() == ""

    panel.add_documents([source])

    assert not (pathlib.Path.cwd() / f"{source.stem}-out").exists()
    assert panel.queue().jobs[0].output == pathlib.Path(f"{source.stem}-out")


def test_a_failure_detail_carries_the_cli_message() -> None:
    detail = BatchPanel._failure_detail(RunResult(exit_code=1, stderr_lines=["config error: boom"]))
    assert detail.startswith("exit 1: ")
    assert "config error: boom" in detail


def test_queue_actions_remove_clear_retry_and_reset(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    panel.queue().add(tmp_path / "a.xml", tmp_path / "out-a")
    second = panel.queue().add(tmp_path / "b.xml", tmp_path / "out-b")
    panel.refresh()

    panel._table.selectRow(0)
    assert panel.remove_selected() is True
    assert panel.queue().jobs == [second]

    panel.queue().note_finished(second, ok=True)
    panel.refresh()
    assert panel.clear_finished() == 1
    assert panel.queue().jobs == []

    third = panel.queue().add(tmp_path / "c.xml", tmp_path / "out-c")
    panel.queue().note_finished(third, ok=False, detail="exit 1: boom")
    panel.refresh()
    assert panel.retry_failed() == 1
    assert third.state.value == "waiting" and third.detail == ""

    panel.queue().note_finished(third, ok=False, detail="boom")
    panel.reset_queue()
    assert third.state.value == "waiting"


def test_queue_rows_are_selectable_with_the_mouse(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    panel.queue().add(tmp_path / "a.xml", tmp_path / "out-a")
    panel.refresh()

    item = panel._table.item(0, 0)
    assert item.flags() & Qt.ItemFlag.ItemIsSelectable


def test_cancel_files_the_running_job_as_cancelled_not_failed(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    class _HangingProcess:
        def __init__(self, args: list[str], **kwargs: object) -> None:
            del args, kwargs
            self._machine = RunStateMachine()
            self.killed = False

        @property
        def state(self) -> RunState:
            return self._machine.state

        def start(self) -> None:
            self._machine.move_to(RunState.STARTING)
            self._machine.move_to(RunState.RUNNING)

        def kill(self) -> None:
            self.killed = True
            self._machine.move_to(RunState.CANCELLING)
            self._machine.move_to(RunState.CANCELLED)

    panel = _panel(monkeypatch, qtbot)
    monkeypatch.setattr("gigaxml.gui.panels.batch.CliProcess", _HangingProcess)
    source, config = _ready_files(tmp_path)
    panel._config.setText(str(config))
    panel._output.setText(str(tmp_path / "out"))
    panel.add_documents([source])

    panel.start()
    panel.cancel()

    job = panel.queue().jobs[0]
    assert job.state is JobState.CANCELLED
    assert job.detail == "cancelled"
    counts = panel.queue().counts()
    assert counts["failed"] == 0
    assert counts["cancelled"] == 1
    assert panel.is_running() is False


def test_restoring_a_cancelled_job_uses_the_current_language(
    monkeypatch: pytest.MonkeyPatch, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    panel = _panel(monkeypatch, qtbot)
    panel.restore_state(
        {
            "config": "",
            "output": "",
            "format": "csv",
            "jobs": [
                (tmp_path / "a.xml", tmp_path / "a-out", JobState.CANCELLED, "已取消"),
            ],
        }
    )

    job = panel.queue().jobs[0]
    assert job.state is JobState.CANCELLED
    assert job.detail == "cancelled"
    assert panel._table.item(0, 2).text() == "cancelled"
