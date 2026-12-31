"""Regression coverage for the v1.6 desktop UI/UX audit fixes (UI-D01 … UI-D19).

Each test drives the real widgets the way a person would: toasts are queued and closed,
dialogs are opened (their ``exec`` is captured instead of blocking), a broken document is
opened and analysed with the real CLI, fields are validated through the library, a batch
job runs to completion and the history panel reads a real report. The checks pin both the
visible outcome and the accessibility contract (focus, contrast tokens, safe defaults).
"""

from __future__ import annotations

import json
import pathlib
import sys
from collections.abc import Callable
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6", reason="the desktop application is an optional extra")

from PySide6.QtCore import QElapsedTimer, QPoint, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMessageBox, QPushButton
from pytestqt.qtbot import QtBot

from gigaxml import __version__
from gigaxml.gui.cli_process import RunResult
from gigaxml.gui.field_rows import FieldRow
from gigaxml.gui.i18n import set_language
from gigaxml.gui.main_window import MainWindow, about_text, shortcuts_text
from gigaxml.gui.panels.batch import BatchPanel
from gigaxml.gui.panels.errors import ErrorPanel
from gigaxml.gui.panels.execution import ExecutionPanel, format_elapsed_compact
from gigaxml.gui.panels.results import format_elapsed
from gigaxml.gui.panels.settings import SettingsPanel
from gigaxml.gui.run_report import RunFailure
from gigaxml.gui.theme import DARK, LIGHT, stylesheet
from gigaxml.gui.widgets import PathLineEdit

REPO = pathlib.Path(__file__).resolve().parent.parent.parent
CATALOGUE = (
    "<catalog><products>"
    '<product id="1"><name>Alpha Lamp</name><qty>5</qty></product>'
    '<product id="2"><name>Beta Suite</name><qty>7</qty></product>'
    "</products></catalog>"
)
CONFIG = """record: /catalog/products/product
fields:
  id:
    path: '@id'
  name:
    path: name
"""


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    return QApplication(sys.argv)


@pytest.fixture
def window(app: QApplication, qtbot: QtBot, tmp_path: pathlib.Path) -> MainWindow:
    del app
    main = MainWindow(state_dir=tmp_path / "state")
    qtbot.addWidget(main)
    yield main
    main.close()
    set_language("en")


def wait_until(qtbot: QtBot, predicate: Callable[[], bool], timeout_ms: int = 60_000) -> bool:
    elapsed = QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        qtbot.wait(25)
        if predicate():
            return True
    return predicate()


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def capture_dialogs(monkeypatch: pytest.MonkeyPatch) -> list[QMessageBox]:
    boxes: list[QMessageBox] = []

    def fake_exec(box: QMessageBox) -> int:
        boxes.append(box)
        box.show()
        QApplication.processEvents()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    return boxes


def button_kind(box: QMessageBox, text: str) -> str:
    for button in box.buttons():
        if button.text().replace("&", "") == text:
            return str(button.property("kind") or "")
    raise AssertionError(f"no button {text!r} in {[b.text() for b in box.buttons()]}")


def button_texts(box: QMessageBox) -> list[str]:
    return [button.text().replace("&", "") for button in box.buttons()]


# --- UI-D01 / D15 / D19: toast stack, position and size -----------------------


def test_toast_stack_shows_three_keeps_full_height_and_promotes_queue(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.resize(1100, 720)
    window.show()
    qtbot.wait(40)
    host = window._toast_host
    host.clear()
    long_message = (
        "A long notification that has to wrap onto at least two lines so the card keeps "
        "the full height its text needs instead of being squeezed into a thin strip."
    )
    for index in range(4):
        host.show_toast(long_message if index == 0 else f"message {index + 1}", "info", 60_000)
    QApplication.processEvents()
    assert len(host.toasts()) == 3
    assert len(host.pending_toasts()) == 1
    for toast in host.toasts():
        assert toast.height() >= 44
        assert toast.width() <= 400
    assert any(toast.height() > 44 for toast in host.toasts()), "wrapped message kept one line"
    assert host.width() <= 400
    parent = host.parentWidget()
    assert parent is not None
    assert host.y() == 22
    assert host.x() + host.width() == parent.width() - 22
    assert host.geometry().right() <= parent.width() - 22

    first = host.toasts()[0]
    first.close_button().click()
    QApplication.processEvents()
    assert len(host.toasts()) == 3
    assert len(host.pending_toasts()) == 0
    assert host.last_message() == "message 4"
    host.clear()
    assert host.toasts() == ()
    assert host.pending_toasts() == ()


def test_toast_at_900px_keeps_its_margin_and_does_not_cover_the_document_card(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    window.resize(900, 600)
    window.show()
    window.tabs().setCurrentWidget(window.document_panel())
    document = write(tmp_path / "doc.xml", CATALOGUE)
    window.document_panel().open_document(document)
    window._toast_host.clear()
    qtbot.wait(60)
    window._toast_host.show_toast("a single short toast", "success", 60_000)
    QApplication.processEvents()
    host = window._toast_host
    parent = host.parentWidget()
    assert parent is not None
    assert host.width() <= 400
    assert host.x() + host.width() == parent.width() - 22
    card = window.document_panel()._info_card
    card_top_left = card.mapTo(parent, QPoint(0, 0))
    card_rect = card.rect().translated(card_top_left)
    assert not host.geometry().intersects(card_rect), "toast covers the current document card"
    window._toast_host.clear()


def test_toast_variant_b_has_icon_hierarchy_and_action(window: MainWindow, qtbot: QtBot) -> None:
    window.resize(1100, 720)
    window.show()
    qtbot.wait(40)
    host = window._toast_host
    host.clear()
    clicked: list[bool] = []
    raw = r"metadata read: C:\data\s10.xml — run Analyse to verify"
    toast = host.show_toast(
        raw,
        "success",
        60_000,
        action_text="Run analysis →",
        action_callback=lambda: clicked.append(True),
    )
    QApplication.processEvents()
    assert toast.message_text() == raw
    assert toast.title_text() == "Metadata read"
    assert toast.body_text() == r"C:\data\s10.xml"
    assert toast.hint_text() == "Run Analyse to verify"
    assert toast.icon_widget().isVisible()
    assert toast.icon_widget().width() == 36
    assert toast._title.wordWrap() is True
    assert toast._body.wordWrap() is True
    assert toast.width() == 400
    assert toast.action_button().text() == "Run analysis →"
    assert toast.action_button().isHidden() is False
    assert toast.close_button().width() == 24
    toast.action_button().click()
    QApplication.processEvents()
    assert clicked == [True]
    assert host.toasts() == ()

    explicit = host.show_toast(
        "raw message",
        "error",
        60_000,
        title="Parse check failed",
        body=r"C:\data\broken.xml",
        hint="Metadata read, see Structure for details",
        action_text="View structure",
    )
    QApplication.processEvents()
    assert explicit.title_text() == "Parse check failed"
    assert explicit.body_text() == r"C:\data\broken.xml"
    assert explicit.hint_text() == "Metadata read, see Structure for details"
    assert explicit.action_button().text() == "View structure"
    assert explicit.state_name() == "error"
    explicit.set_dark(True)
    assert not explicit.icon_widget().grab().isNull()

    host.clear()
    window._notify("older success", 60_000, "success")
    window._notify("older info", 60_000, "info")
    window._notify("latest error", 60_000, "error")
    QApplication.processEvents()
    assert [toast.title_text() for toast in host.toasts()] == ["Latest error"]
    host.clear()


# --- UI-D02: execution inline validation --------------------------------------


def test_execution_missing_output_shows_inline_error_and_focus(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    window.show()
    window.tabs().setCurrentWidget(window.execution_panel())
    qtbot.wait(40)
    panel = window.execution_panel()
    source = write(tmp_path / "doc.xml", CATALOGUE)
    panel._source.setText(str(source))
    panel._output.setText("")
    panel.start()
    QApplication.processEvents()
    assert panel._output_error.isHidden() is False
    assert panel._output_error.text() == "Choose an output directory first."
    assert panel._output.property("state") == "error"
    assert panel._source_error.isHidden() is True
    assert panel._counts.text() == "choose an input and an output first"
    assert panel._output.hasFocus() or window.focusWidget() is panel._output

    panel._output.setText(str(tmp_path / "out.csv"))
    QApplication.processEvents()
    assert panel._output_error.isHidden() is True
    assert panel._output.property("state") in ("", None)


# --- UI-D03 / D05: error cards, validation badge, broken document --------------


def test_broken_document_validation_badge_toast_and_structure_error_card(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    broken = write(tmp_path / "broken.xml", "<catalog><products>")
    document_panel = window.document_panel()
    window._toast_host.clear()
    assert document_panel.open_document(broken) is True
    assert document_panel.validation_state() == "unchecked"
    assert document_panel.validation_badge_text() == "Not checked yet"
    assert "Metadata read" in document_panel.validation_note_text()
    toasts = window._toast_host.toasts()
    assert toasts and toasts[-1].state_name() == "success"
    assert "metadata read" in toasts[-1].message_text()
    assert document_panel._hero.maximumHeight() <= 88
    assert document_panel._compact_hint.isHidden() is False
    assert document_panel._hero_title.isHidden() is True

    structure = window.structure_panel()
    structure.set_document(broken)
    structure.analyze()
    assert wait_until(qtbot, lambda: structure.run_result() is not None)
    assert wait_until(qtbot, lambda: not structure._pump.isActive())
    assert structure.report() is None
    assert structure._status.text() == "analysis failed"
    card = structure.error_card()
    assert card.is_showing() is True
    assert card.title_text() == "Analysis failed"
    assert card.detail_text().strip() != ""
    assert card.detail_text() == structure.run_result().warnings[0]
    assert card._detail.wordWrapMode() == card._detail.wordWrapMode().WrapAnywhere
    assert card._detail.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert [button.text() for button in card.action_buttons()] == ["Retry", "Go to Fields"]
    card.copy_button().click()
    QApplication.processEvents()
    assert QApplication.clipboard().text() == card.detail_text()
    assert document_panel.validation_state() == "invalid"
    assert document_panel.validation_badge_text() == "Parse check failed"
    assert document_panel._info_card._badge.property("state") == "error"
    assert document_panel.validation_note_text().strip() != ""
    assert window._toast_host.toasts()[-1].state_name() == "error"
    assert "parse check failed" in window._toast_host.last_message()
    card.action_buttons()[1].click()
    assert window.tabs().currentWidget() is window.field_panel()


def test_valid_document_reports_parse_check_passed(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    document = write(tmp_path / "good.xml", CATALOGUE)
    window._toast_host.clear()
    assert window.document_panel().open_document(document) is True
    assert window.document_panel().validation_state() == "unchecked"
    assert window.document_panel().validation_badge_text() == "Not checked yet"
    message = window._toast_host.last_message()
    assert "metadata read" in message
    assert window._toast_host.toasts()[-1].state_name() == "success"
    structure = window.structure_panel()
    structure.analyze()
    assert wait_until(qtbot, lambda: structure.run_result() is not None)
    assert wait_until(qtbot, lambda: not structure._pump.isActive())
    assert structure.report() is not None
    assert window.document_panel().validation_state() == "valid"
    assert window.document_panel().validation_badge_text() == "Parse check passed"
    window._toast_host.clear()


def test_preview_failure_shows_a_wrapping_error_card(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    document = write(tmp_path / "doc.xml", CATALOGUE)
    panel = window.preview_panel()
    panel.set_source(document)
    panel.set_config(
        {"record": "/catalog/products/product", "fields": {"qty": {"path": "name", "type": "int"}}}
    )
    panel.set_limit(2)
    panel.preview()
    assert wait_until(qtbot, lambda: panel.run_result() is not None)
    assert wait_until(qtbot, lambda: not panel._pump.isActive())
    run = panel.run_result()
    assert run is not None and not run.ok
    card = panel.error_card()
    assert card.is_showing() is True
    assert card.title_text() == "Preview failed"
    assert card.detail_text().strip() != ""
    assert card._detail.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert [button.text() for button in card.action_buttons()] == ["Retry", "Go to Fields"]
    card.copy_button().click()
    QApplication.processEvents()
    assert QApplication.clipboard().text() == card.detail_text()
    card.action_buttons()[1].click()
    assert window.tabs().currentWidget() is window.field_panel()


# --- UI-D04: localized field errors and row hints -----------------------------


def test_fields_show_localized_structured_errors_and_row_hints(
    window: MainWindow,
) -> None:
    panel = window.field_panel()
    panel.set_record_path("/catalog/products/product")
    set_language("zh")
    try:
        panel.set_rows([FieldRow("id", "@id"), FieldRow("id", "name")])
        result = panel.validate_now()
        assert result.ok is False
        assert result.error_kind == "duplicateName"
        assert "字段名重复" in panel.message_text()
        hints = panel.row_hints()
        assert set(hints) == {0, 1}
        assert "第 1 行" in hints[1] and "id" in hints[1]
        assert panel._row_hint.isHidden() is False
        assert "第 2 行" in panel._row_hint.text()
        assert panel._export.isEnabled() is False
        for row in (0, 1):
            assert panel._table.cellWidget(row, 0).property("state") == "error"
            assert panel._table.cellWidget(row, 1).property("state") == "error"
            assert "id" in panel._table.cellWidget(row, 0).toolTip()

        panel.set_rows([FieldRow("", "name")])
        result = panel.validate_now()
        assert result.error_kind == "emptyName"
        assert panel.row_hints()[0] == "字段名不能为空"
        assert "第 1 行：字段名不能为空" in panel.message_text()

        panel.set_rows([FieldRow("id", "")])
        result = panel.validate_now()
        assert result.error_kind == "emptyPath"
        assert panel.row_hints()[0] == "字段路径不能为空"
        assert panel._table.cellWidget(0, 1).property("state") == "error"

        panel.set_rows([FieldRow("id", "@id")])
        result = panel.validate_now()
        assert result.ok is True
        assert panel._row_hint.isHidden() is True
        assert panel._export.isEnabled() is True
        assert panel._table.cellWidget(0, 0).property("state") in ("", None)
    finally:
        set_language("en")


# --- UI-D06 / D16 / D17: compact dialogs, content, safe defaults ---------------


def test_four_dialogs_are_compact_single_primary_localized_and_safe(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "gigaxml.gui.main_window._homepage", lambda: "https://github.com/example/gigaxml"
    )
    boxes = capture_dialogs(monkeypatch)
    window._show_about()
    window._show_shortcuts()
    assert window._confirm_switch_during_run() is False
    assert window._ask_close_action() == "cancel"
    assert len(boxes) == 4
    for box in boxes:
        assert 420 <= box.width() <= 560, (box.windowTitle(), box.width())
        kinds = [str(button.property("kind") or "") for button in box.buttons()]
        assert kinds.count("primary") == 1, (box.windowTitle(), button_texts(box), kinds)
        assert box.defaultButton() is not None
        assert box.escapeButton() is not None
        assert box.defaultButton() is box.escapeButton()
        assert box.defaultButton().property("kind") in ("primary", "secondary")
        assert box.focusWidget() is box.defaultButton(), (
            box.windowTitle(),
            box.focusWidget(),
            box.defaultButton(),
        )

    about, shortcuts, switch, close = boxes
    assert set(button_texts(about)) == {"Copy link", "Close"}
    assert button_kind(about, "Close") == "primary"
    assert button_kind(about, "Copy link") == "secondary"
    assert about.defaultButton().text() == "Close"
    assert about.escapeButton().text() == "Close"

    assert button_texts(shortcuts) == ["Close"]
    assert button_kind(shortcuts, "Close") == "primary"

    assert set(button_texts(switch)) == {"Switch anyway", "Cancel"}
    assert button_kind(switch, "Switch anyway") == "danger"
    assert button_kind(switch, "Cancel") == "primary"
    assert switch.defaultButton().text() == "Cancel"
    assert switch.escapeButton().text() == "Cancel"

    assert set(button_texts(close)) == {"Minimize", "Close", "Cancel"}
    assert button_kind(close, "Minimize") == "primary"
    assert button_kind(close, "Close") == "danger"
    assert button_kind(close, "Cancel") == "secondary"
    assert close.defaultButton().text() == "Cancel"
    assert close.escapeButton().text() == "Cancel"

    set_language("zh")
    try:
        boxes.clear()
        window._show_about()
        window._confirm_switch_during_run()
        window._ask_close_action()
        zh_about, zh_switch, zh_close = boxes
        assert "关闭" in button_texts(zh_about)
        assert set(button_texts(zh_switch)) == {"仍然切换", "取消"}
        assert set(button_texts(zh_close)) == {"最小化", "关闭", "取消"}
        assert zh_close.defaultButton().text() == "取消"
        assert zh_close.escapeButton().text() == "取消"
    finally:
        set_language("en")


def test_about_and_shortcuts_text_are_informative_and_short() -> None:
    about = about_text()
    assert __version__ in about
    assert "MIT" in about
    assert "Python" in about
    assert "PySide6" in about
    assert "<a href=" in about
    assert "github.com" in about
    assert len(about) > 100
    shortcuts = shortcuts_text()
    assert "<table" in shortcuts
    assert "border-radius:5px" in shortcuts
    assert "Pages" in shortcuts and "Files" in shortcuts and "Dialogs" in shortcuts
    assert "Ctrl+1…8" in shortcuts and "Ctrl+O" in shortcuts and "Esc" in shortcuts
    assert "Confirm the focused button" in shortcuts


# --- UI-D07 / D11 / D13: path fields, batch validation, elapsed, details -------


def test_path_fields_elide_in_the_middle_copy_and_keep_the_full_value(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    window.resize(1000, 700)
    window.show()
    window.tabs().setCurrentWidget(window.execution_panel())
    qtbot.wait(40)
    panel = window.execution_panel()
    long_path = str(tmp_path / "a-very-long-folder-name" / "another-long-folder" / "catalogue.xml")
    panel._source.setText(long_path)
    panel._source.setFocus()
    panel._output.setFocus()
    QApplication.processEvents()
    assert isinstance(panel._source, PathLineEdit)
    assert panel._source.text() == long_path
    assert panel._source.toolTip() == long_path
    displayed = painted_text(panel._source)
    assert displayed != long_path
    assert "…" in displayed
    panel._source_copy.click()
    QApplication.processEvents()
    assert QApplication.clipboard().text() == long_path

    batch = window._batch
    assert isinstance(batch._output, PathLineEdit)
    labels = [label.text() for label in batch.findChildren(QLabel)]
    assert "Output directory" in labels
    batch._output.setText(str(tmp_path / "batch-out"))
    batch._output_copy.click()
    QApplication.processEvents()
    assert QApplication.clipboard().text() == str(tmp_path / "batch-out")


def test_batch_validates_with_red_border_focus_and_shows_completion_detail(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    window.resize(1100, 720)
    window.show()
    window.tabs().setCurrentWidget(window._batch)
    qtbot.wait(40)
    batch: BatchPanel = window._batch
    document = write(tmp_path / "doc.xml", CATALOGUE)
    config = write(tmp_path / "config.yaml", CONFIG)
    output = tmp_path / "batch-out"
    batch.add_documents([document])
    batch._config.setText("")
    batch._output.setText("")
    batch.start()
    QApplication.processEvents()
    assert batch._config_error.isHidden() is False
    assert batch._config_error.text() == "Choose a config file before starting."
    assert batch._message.isHidden() is True
    assert batch._config.property("state") == "error"
    assert batch._config.hasFocus() or window.focusWidget() is batch._config
    assert batch.message_text() == "Choose a config file before starting."

    batch._config.setText(str(config))
    batch.start()
    QApplication.processEvents()
    assert batch._output_error.isHidden() is False
    assert batch._output_error.text() == "Choose an output directory before starting."
    assert batch._message.isHidden() is True
    assert batch._output.property("state") == "error"
    assert batch.message_text() == "Choose an output directory before starting."

    batch._output.setText(str(output))
    batch.start()
    assert wait_until(qtbot, lambda: not batch.is_running(), timeout_ms=120_000)
    assert wait_until(
        qtbot,
        lambda: batch._table.item(0, 2) is not None and "rows" in batch._table.item(0, 2).text(),
        timeout_ms=10_000,
    )
    detail = batch._table.item(0, 2).text()
    assert "rows" in detail
    assert "ms" in detail or "s" in detail
    assert any(output.rglob("*.csv"))
    assert any(output.rglob("run-report.json"))
    assert batch._config_error.isHidden() is True
    assert batch._output_error.isHidden() is True


def test_batch_success_detail_reads_the_report_and_elapsed_formats_agree(
    tmp_path: pathlib.Path,
) -> None:
    assert format_elapsed_compact(0.014) == "14 ms"
    assert format_elapsed_compact(0.0) == "0 ms"
    assert format_elapsed_compact(3.2) == "3.2s"
    assert format_elapsed(0.014) == "14 ms"
    assert format_elapsed(3.2) == "3.2 s"

    directory = tmp_path / "job"
    directory.mkdir()
    report = {
        "rows": 1234,
        "elapsed_seconds": 0.014,
        "output": str(directory / "result.csv"),
    }
    (directory / "run-report.json").write_text(json.dumps(report), encoding="utf-8")
    job = SimpleNamespace(output=directory)
    outcome = RunResult(exit_code=0, summary=None)
    detail = BatchPanel._success_detail(job, outcome)
    assert "1,234 rows" in detail
    assert "14 ms" in detail
    assert "result.csv" in detail


def test_execution_finished_run_uses_compact_elapsed_and_scrolls_to_top(
    window: MainWindow, qtbot: QtBot, tmp_path: pathlib.Path
) -> None:
    window.resize(1000, 600)
    window.show()
    window.tabs().setCurrentWidget(window.execution_panel())
    qtbot.wait(40)
    panel: ExecutionPanel = window.execution_panel()
    document = write(tmp_path / "doc.xml", CATALOGUE)
    config = write(tmp_path / "config.yaml", CONFIG)
    panel._source.setText(str(document))
    panel._config.setText(str(config))
    panel._output.setText(str(tmp_path / "out.csv"))
    panel._scroll.verticalScrollBar().setValue(panel._scroll.verticalScrollBar().maximum())
    panel.start()
    assert wait_until(qtbot, lambda: not panel.is_running(), timeout_ms=120_000)
    assert wait_until(qtbot, lambda: panel._run_result is not None)
    qtbot.wait(120)
    elapsed = panel._stat_elapsed.value_text()
    assert elapsed.endswith(" ms") or elapsed.endswith("s")
    assert elapsed != "0.0s"
    assert elapsed in panel._counts.text()
    assert panel._scroll.verticalScrollBar().value() == 0


# --- UI-D08 / D09 / D10 / D12 / D14 / D19 -------------------------------------


def test_settings_language_section_uses_the_new_user_facing_copy(
    window: MainWindow,
) -> None:
    panel: SettingsPanel = window._settings
    assert panel._language_card.title_text() == "Interface language"
    texts = [label.text() for label in panel.findChildren(QLabel)]
    assert "Display language" in texts
    assert "Interface language" in texts
    note = panel._language_note.text()
    assert note == (
        "Changes apply immediately. If a task is still running, you will be asked to confirm first."
    )
    assert "reload" not in note.lower()


def _contains_color(pixmap: object, color: str) -> bool:
    from PySide6.QtGui import QColor

    image = pixmap.toImage()  # type: ignore[attr-defined]
    target = QColor(color)
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() < 128:
                continue
            if (
                abs(pixel.red() - target.red()) <= 24
                and abs(pixel.green() - target.green()) <= 24
                and abs(pixel.blue() - target.blue()) <= 24
            ):
                return True
    return False


def test_menu_icons_use_accent_and_explicit_dim_disabled_state(
    window: MainWindow,
) -> None:
    assert window._menu_icons
    action, _name = window._menu_icons[0]
    assert not action.icon().isNull()
    normal = action.icon().pixmap(18, QIcon.Mode.Normal, QIcon.State.Off)
    disabled = action.icon().pixmap(18, QIcon.Mode.Disabled, QIcon.State.Off)
    assert _contains_color(normal, LIGHT["acc"])
    assert not _contains_color(normal, LIGHT["dim"])
    assert _contains_color(disabled, LIGHT["dim"])
    assert not _contains_color(disabled, LIGHT["acc"])
    window._apply_theme("dark")
    normal = action.icon().pixmap(18, QIcon.Mode.Normal, QIcon.State.Off)
    disabled = action.icon().pixmap(18, QIcon.Mode.Disabled, QIcon.State.Off)
    assert _contains_color(normal, DARK["acc"])
    assert _contains_color(disabled, DARK["dim"])
    assert not _contains_color(normal, LIGHT["acc"])
    window._apply_theme("light")


def test_history_shows_source_basename_tooltip_row_actions_and_selection(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    directory = tmp_path / "run"
    directory.mkdir()
    source = tmp_path / "deep" / "folder" / "catalogue.xml"
    source.parent.mkdir(parents=True)
    source.write_text(CATALOGUE, encoding="utf-8")
    output = directory / "out.csv"
    output.write_text("id\n1\n", encoding="utf-8")
    report = {
        "status": "ok",
        "source": str(source),
        "rows": 2,
        "elapsed_seconds": 0.014,
        "peak_rss_mb": 14.0,
        "output": str(output),
        "format": "csv",
    }
    (directory / "run-report.json").write_text(json.dumps(report), encoding="utf-8")
    window.job_history().note(output, checkpointing=False, config=None)
    panel = window.history_panel()
    panel.refresh()
    assert panel.row_count() == 1
    assert panel._table.columnCount() == 7
    assert panel._table.horizontalHeaderItem(6).text() == "Actions"
    assert panel.cell(0, 1) == "catalogue.xml"
    assert panel._table.item(0, 1).toolTip() == str(source)
    action = panel._table.cellWidget(0, 6)
    assert isinstance(action, QPushButton)
    assert action.text() == "⋯"
    assert action.toolTip() == "Row actions"
    panel._table.selectRow(0)
    assert panel.selected() is not None
    assert panel.selected().source == source
    qss = QApplication.instance().styleSheet()
    assert "QTableWidget#history_table::item:selected" in qss
    assert LIGHT["sel_row"] in qss
    assert panel._table.textElideMode() == Qt.TextElideMode.ElideMiddle
    menu = panel._context_menu(panel.selected())
    labels = [menu_action.text() for menu_action in menu.actions()]
    assert labels == [
        "Resume this job",
        "Forget this directory",
        "Copy report path",
        "Copy directory path",
    ]
    for menu_action in menu.actions():
        assert not menu_action.icon().isNull()


def test_empty_states_exist_and_document_hero_collapses_after_open(
    window: MainWindow, tmp_path: pathlib.Path
) -> None:
    structure = window.structure_panel()
    assert structure.empty_state().isHidden() is False
    assert structure._empty_card.isHidden() is False
    assert structure._controls_card.isHidden() is True
    assert structure._splitter.isHidden() is True
    assert structure._analyze.isEnabled() is False

    execution = window.execution_panel()
    assert execution.empty_state().isHidden() is False
    assert execution._empty_card.isHidden() is False
    assert window.preview_panel().empty_state().isHidden() is False
    assert window.history_panel().empty_state().isHidden() is False
    assert window._batch.empty_state().isHidden() is False

    document_panel = window.document_panel()
    assert document_panel._hero.minimumHeight() >= 232
    document = write(tmp_path / "doc.xml", CATALOGUE)
    assert document_panel.open_document(document) is True
    assert document_panel._hero.minimumHeight() == 72
    assert document_panel._hero.maximumHeight() == 88
    assert document_panel._compact_hint.isHidden() is False
    assert structure._empty_card.isHidden() is True
    assert structure._controls_card.isHidden() is False
    assert structure._splitter.isHidden() is False
    execution.set_source(str(document))
    assert execution._empty_card.isHidden() is True


def test_structure_candidate_table_scrolls_internally_and_elides_paths(
    window: MainWindow,
) -> None:
    structure = window.structure_panel()
    table = structure._candidates
    assert table.verticalScrollMode() == table.ScrollMode.ScrollPerPixel
    assert table.horizontalScrollMode() == table.ScrollMode.ScrollPerPixel
    assert table.textElideMode() == Qt.TextElideMode.ElideMiddle
    assert table.wordWrap() is False
    assert table.minimumHeight() >= 140
    assert "Scroll inside this table" in table.toolTip()
    assert table.columnWidth(0) >= 160
    assert window.minimumWidth() == 900


def test_error_panel_localizes_the_classification_and_copies_technical_details(
    app: QApplication, qtbot: QtBot
) -> None:
    del app
    set_language("zh")
    try:
        panel = ErrorPanel()
        qtbot.addWidget(panel)
        failure = RunFailure(
            error_type="ConfigError",
            message="could not parse the config",
            output_complete=False,
            partial_path=None,
            had_report=False,
        )
        panel.show_failure(
            failure, ["ConfigError: could not parse the config", "OSError: [Errno 2]"]
        )
        assert "配置文件读取失败" in panel.kind_text()
        assert "ConfigError" not in panel.kind_text()
        assert panel.message_text() == "展开「技术详情」可查看原始错误。"
        assert "归类" not in panel.message_text()
        assert panel.stderr_text().startswith("ConfigError:")
        assert "OSError" in panel.stderr_text()
        assert panel._toggle.text() == "显示技术详情"
        panel._toggle.click()
        assert panel.is_stderr_expanded() is True
        assert panel._toggle.text() == "隐藏技术详情"
        panel._toggle.click()
        assert panel.is_stderr_expanded() is False
        assert panel._toggle.text() == "显示技术详情"
        panel.copy_technical_button().click()
        QApplication.processEvents()
        assert QApplication.clipboard().text() == panel.stderr_text()
    finally:
        set_language("en")


def test_desktop_stylesheet_has_two_pixel_focus_rings_and_danger_outline() -> None:
    for dark in (False, True):
        qss = stylesheet(dark)
        palette = DARK if dark else LIGHT
        assert "QPushButton:focus { border: 2px solid" in qss
        assert 'QPushButton[kind="danger"]:focus { border: 2px solid' in qss
        assert "QMessageBox QPushButton:focus { border: 2px solid" in qss
        danger_rule = qss[qss.index('QPushButton[kind="danger"] {') :]
        danger_rule = danger_rule[: danger_rule.index("}")]
        assert "background: transparent;" in danger_rule
        assert f"color: {palette['danger_text']};" in danger_rule


def painted_text(field: PathLineEdit) -> str:
    """The painted text of a PathLineEdit (its ``text()`` is overridden to the full value)."""
    return QLineEdit.text(field)
