"""The desktop panels share one analysis report instead of re-running ``inspect``.

Before WS2, selecting a candidate started ``inspect --generate-config`` for the example
values, clicking "From candidate" started another ``inspect --generate-config``, and the
execution panel started ``inspect --json`` just to guess a total. These tests pin the new
contract: the only ``inspect`` child is the one the structure panel runs, the config comes
from the parser-free renderer, type inference uses one bounded ``sample``, and the total
comes from the shared report (or stays unknown).
"""

from __future__ import annotations

import pathlib
import sys
from collections.abc import Callable

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

import yaml
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from gigaxml.gui.main_window import MainWindow
from gigaxml.gui.panels import execution as execution_module
from gigaxml.gui.panels import fields as fields_module
from gigaxml.gui.panels import structure as structure_module
from gigaxml.gui.panels.execution import ExecutionPanel
from gigaxml.gui.progress import Progress
from gigaxml.inspect import generate_config, inspect_document

REPO = pathlib.Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "tests" / "fixtures"
RECORD = "/catalog/products/product"


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


@pytest.fixture
def window(app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path) -> MainWindow:
    assert QApplication.instance() is app
    main = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(main)
    return main


def _wait(qtbot: QtBot, predicate: Callable[[], bool], timeout_ms: int = 60_000) -> bool:
    from PySide6.QtCore import QElapsedTimer

    elapsed = QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        qtbot.wait(25)
        if predicate():
            return True
    return predicate()


def _open_and_analyze(
    window: MainWindow, qtbot: QtBot, source: pathlib.Path
) -> structure_module.StructurePanel:
    assert window.document_panel().open_document(source) is True
    structure = window.structure_panel()
    structure.analyze()
    assert _wait(qtbot, lambda: structure.report() is not None), "inspect never finished"
    return structure


def _select_path(structure: structure_module.StructurePanel, path: str) -> None:
    from gigaxml.gui.panels.structure import _REPORT_INDEX_ROLE

    table = structure._candidates
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        if item is not None and item.data(_REPORT_INDEX_ROLE) is not None and item.text() == path:
            structure.select_candidate(row)
            return
    raise AssertionError(f"{path} is not in the candidate table")


def _record_processes(monkeypatch: pytest.MonkeyPatch, *modules: object) -> list[list[str]]:
    commands: list[list[str]] = []
    for module in modules:
        original = module.CliProcess  # type: ignore[attr-defined]

        class Recording(original):  # type: ignore[valid-type, misc]
            def __init__(self, args: list[str], **kwargs: object) -> None:
                commands.append(list(args))
                super().__init__(args, **kwargs)

        monkeypatch.setattr(module, "CliProcess", Recording)
    return commands


def test_the_workflow_starts_only_one_inspect_child(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _record_processes(monkeypatch, structure_module, fields_module, execution_module)
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    report = structure.report()
    assert report is not None

    _select_path(structure, RECORD)
    assert _wait(
        qtbot,
        lambda: structure.example_values() is not None or bool(structure.example_failure()),
    ), "the example sample never finished"
    assert structure.example_failure() == ""

    fields = window.field_panel()
    fields.regenerate_from_candidate()
    assert _wait(qtbot, lambda: not fields.is_regenerating()), "the type sample never finished"
    assert fields.result() is not None and fields.result().ok, fields.message_text()

    execution = window.execution_panel()
    assert execution.total() == 3, "the total did not come from the shared report"
    assert execution._probe is None, "the execution panel started an inspect probe"

    inspects = [command for command in commands if command and command[0] == "inspect"]
    assert len(inspects) == 1, f"expected one inspect child, got {inspects}"
    assert all(command[0] == "sample" for command in commands if command[0] != "inspect")


def test_structure_example_chain_writes_the_cli_equivalent_config_and_only_samples(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    report = structure.report()
    assert report is not None
    commands = _record_processes(monkeypatch, structure_module)
    _select_path(structure, RECORD)
    assert _wait(
        qtbot,
        lambda: structure.example_values() is not None or bool(structure.example_failure()),
    )
    assert structure.example_failure() == ""

    assert len(commands) == 1, commands
    assert commands[0][0] == "sample"
    assert "-n" in commands[0] and commands[0][commands[0].index("-n") + 1] == "1"
    directory = structure.example_directory()
    assert directory is not None
    written = (directory / "config.yaml").read_text(encoding="utf-8")
    assert written == generate_config(inspect_document(source), candidate_index=1)
    values = structure.example_values()
    assert values is not None and "Alpha Lamp" in "".join(values.values())


def test_fields_regenerate_uses_the_shared_report_and_one_bounded_sample(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _record_processes(monkeypatch, fields_module)
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)

    panel = window.field_panel()
    panel.regenerate_from_candidate()
    assert _wait(qtbot, lambda: not panel.is_regenerating())

    assert len(commands) == 1, commands
    assert commands[0][0] == "sample"
    assert commands[0][commands[0].index("-n") + 1] == str(fields_module.TYPE_SAMPLE_ROWS)
    assert panel.type_of("price") == "float", (
        panel.message_text(),
        panel._sample_output,
        panel._sample_output.exists() if panel._sample_output else None,
        list(panel._regenerate_directory.iterdir()) if panel._regenerate_directory else None,
    )
    assert "sampled records" in panel.message_text()
    generated = panel.generated_config_path()
    assert generated is not None and generated.is_file()
    payload = yaml.safe_load(generated.read_text(encoding="utf-8"))
    assert payload["record"] == RECORD
    assert payload["fields"]["price"]["type"] == "float"


def test_fields_regenerate_without_inference_starts_no_child(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _record_processes(monkeypatch, fields_module)
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)

    panel = window.field_panel()
    panel.set_infer_types(False)
    panel.regenerate_from_candidate()

    assert not panel.is_regenerating(), "no child should have been started"
    assert commands == []
    assert {row.name: row.type_name for row in panel.rows()}["price"] == "string"
    assert "sampled records" not in panel.message_text()
    assert panel.result() is not None and panel.result().ok


def test_fields_generated_config_tracks_manual_edits(window: MainWindow, qtbot: QtBot) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    panel = window.field_panel()
    panel.set_infer_types(False)
    panel.regenerate_from_candidate()
    assert panel.set_field_type("price", "float") is True
    generated = panel.generated_config_path()
    assert generated is not None
    payload = yaml.safe_load(generated.read_text(encoding="utf-8"))
    assert payload["fields"]["price"]["type"] == "float"


def test_fields_sample_failure_keeps_the_base_config_and_says_so(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    panel = window.field_panel()
    panel.set_source(tmp_path / "missing.xml")
    panel.regenerate_from_candidate()
    assert _wait(qtbot, lambda: not panel.is_regenerating())
    assert panel.result() is not None and panel.result().ok, panel.message_text()
    assert {row.name: row.type_name for row in panel.rows()}["price"] == "string"
    assert panel.message_text()


def test_fields_sample_with_no_rows_leaves_every_type_as_string(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    monkeypatch.setattr(fields_module, "read_table", lambda _path: ((), ()))
    panel = window.field_panel()
    panel.regenerate_from_candidate()
    assert _wait(qtbot, lambda: not panel.is_regenerating())
    assert {row.name: row.type_name for row in panel.rows()}["price"] == "string"
    assert "no records" in panel.message_text()


def test_execution_total_is_indeterminate_without_a_report(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    del app

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the execution panel must not start inspect without a report")

    monkeypatch.setattr(execution_module, "CliProcess", forbidden)
    panel = ExecutionPanel()
    panel._source.setText("in.xml")
    panel._record_path.setText(RECORD)
    panel._probe_total()
    assert panel.total() is None
    assert panel._probe is None
    panel._show(Progress(records=500, rows=500, rejected=0, elapsed_seconds=1.0))
    assert panel._bar.maximum() == 0
    assert "%" not in panel._counts.text()
    panel.shutdown()


def test_execution_total_follows_the_record_path_and_clears_on_document_change(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    execution = window.execution_panel()
    assert execution.total() == 3

    execution._record_path.setText("/not/in/this/document")
    assert execution.total() is None
    execution._record_path.setText(RECORD)
    assert execution.total() == 3

    other = tmp_path / "other.xml"
    other.write_text(
        "<catalog><products><product id='1'><name>One</name></product></products></catalog>",
        encoding="utf-8",
    )
    window.document_panel().open_document(other)
    assert execution.total() is None
    assert execution._source.text() == str(other)


def test_execution_follows_the_fields_config_until_the_user_chooses_one(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    fields = window.field_panel()
    fields.set_infer_types(False)
    fields.regenerate_from_candidate()
    execution = window.execution_panel()
    generated = fields.generated_config_path()
    assert generated is not None
    assert execution._config.text() == str(generated)

    chosen = tmp_path / "chosen.yaml"
    chosen.write_text(
        "record: /catalog/products/product\nfields:\n  id:\n    path: '@id'\n",
        encoding="utf-8",
    )
    execution.set_config(chosen)
    fields.regenerate_from_candidate()
    assert execution._config.text() == str(chosen), "an explicit choice must win"


def test_typing_a_config_path_counts_as_the_users_choice(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)
    fields = window.field_panel()
    fields.set_infer_types(False)
    fields.regenerate_from_candidate()
    execution = window.execution_panel()
    chosen = tmp_path / "typed.yaml"
    chosen.write_text(
        "record: /catalog/products/product\nfields:\n  id:\n    path: '@id'\n",
        encoding="utf-8",
    )
    execution._config.setText(str(chosen))
    execution._config.editingFinished.emit()
    fields.regenerate_from_candidate()
    assert execution._config.text() == str(chosen)


def test_fields_regenerate_without_a_shared_report_uses_the_candidate_alone(
    app: QApplication, tmp_path: pathlib.Path
) -> None:
    del app
    from gigaxml.gui.inspect_report import Candidate
    from gigaxml.gui.panels.fields import FieldConfigPanel

    candidate = Candidate(
        path=RECORD,
        score=1.0,
        count=3,
        shape_consistency=1.0,
        repeat_score=1.0,
        nested_inside=None,
        depth=3,
        child_tags=("name", "price"),
        attribute_names=("id",),
    )
    panel = FieldConfigPanel()
    panel.set_source(tmp_path / "doc.xml")
    panel.set_candidate(candidate, 0)
    panel.set_infer_types(False)
    panel.regenerate_from_candidate()
    assert panel.record_path() == RECORD
    assert [row.name for row in panel.rows()] == ["id", "name", "price"]
    assert panel.result() is not None and panel.result().ok
    panel.shutdown()


def test_fields_sample_that_writes_no_file_falls_back_to_strings(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gigaxml.gui.cli_process import RunResult

    source = FIXTURES / "two_records.xml"
    structure = _open_and_analyze(window, qtbot, source)
    _select_path(structure, RECORD)

    class FakeProcess:
        def __init__(self, args: list[str], **kwargs: object) -> None:
            del args
            self._on_finished = kwargs.get("on_finished")
            self.is_running = False

        def start(self) -> None:
            if callable(self._on_finished):
                self._on_finished(RunResult(exit_code=0))

        def kill(self) -> None:
            pass

    monkeypatch.setattr(fields_module, "CliProcess", FakeProcess)
    panel = window.field_panel()
    panel.regenerate_from_candidate()
    assert _wait(qtbot, lambda: not panel.is_regenerating())
    assert {row.name: row.type_name for row in panel.rows()}["price"] == "string"
    assert "wrote no rows" in panel.message_text()


def test_structure_example_request_without_a_report_or_bad_index(
    window: MainWindow, qtbot: QtBot
) -> None:
    structure = window.structure_panel()
    structure.set_document(FIXTURES / "two_records.xml")
    structure._request_example_values(0)
    assert "no analysis report" in structure.example_failure()

    structure = _open_and_analyze(window, qtbot, FIXTURES / "two_records.xml")
    structure._request_example_values(99)
    assert "does not exist" in structure.example_failure()
