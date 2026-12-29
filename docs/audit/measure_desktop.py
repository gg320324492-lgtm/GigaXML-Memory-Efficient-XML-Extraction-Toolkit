#!/usr/bin/env python3
"""Measure the desktop window's real shared-report workflow, headless.

This drives the real ``MainWindow`` and its panels on Qt's offscreen platform,
following the post-WS2 user workflow: open the document -> Structure analyze (the
single full ``inspect`` child) -> select the candidate (one ``sample -n 1`` child
for example values) -> Fields regenerate from that candidate with type inference
(one bounded 200-record ``sample`` child) -> Execution reads its total from the
shared report without starting a child.  ``CliProcess.start`` is wrapped so every
CLI child launched along the way is recorded and counted.

The pre-WS2 version of this script drove the three panels in isolation.  After WS2
the Execution panel no longer probes with its own ``inspect`` child when a shared
report is present, so the isolated script waited for its 120 s timeout; this version
exercises the real shared-report wiring instead.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import tempfile
import time
from typing import Any


def _wait(app: Any, predicate: Any, timeout: float, what: str) -> float:
    started = time.perf_counter()
    while not predicate():
        if time.perf_counter() - started >= timeout:
            raise TimeoutError(f"{what} did not finish within {timeout}s")
        app.processEvents()
        time.sleep(0.02)
    return time.perf_counter() - started


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", default="s100.xml")
    parser.add_argument("--record-path", default="/catalog/products/product")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from gigaxml.gui.main_window import MainWindow
    from gigaxml.gui.panels.structure import _REPORT_INDEX_ROLE
    from gigaxml.workbench.cli_process import CliProcess

    recorded: list[dict[str, Any]] = []
    original_start = CliProcess.start

    def counting_start(self: CliProcess) -> None:
        recorded.append({"argv": list(self._args), "t_rel_s": round(time.perf_counter(), 3)})
        return original_start(self)

    CliProcess.start = counting_start
    app = QApplication.instance() or QApplication([])
    source = str((pathlib.Path(args.data_dir) / args.source).resolve())
    results: dict[str, Any] = {"source": source, "record_path": args.record_path}
    window: Any = None
    try:
        with tempfile.TemporaryDirectory(prefix="ws2-desktop-") as state_dir:
            window = MainWindow(state_dir=pathlib.Path(state_dir))
            workflow_started = time.perf_counter()

            started = time.perf_counter()
            opened = window.document_panel().open_document(source)
            results["document_open_seconds"] = round(time.perf_counter() - started, 3)
            results["document_opened"] = opened
            if not opened:
                raise RuntimeError(f"document was not opened: {source}")

            structure = window.structure_panel()
            started = time.perf_counter()
            structure.analyze()
            _wait(
                app,
                lambda: structure.report() is not None,
                args.timeout,
                "Structure analyze",
            )
            app.processEvents()
            report = structure.report()
            if report is None:
                raise RuntimeError("Structure analyze produced no report")
            results["structure_analyze"] = {
                "seconds": round(time.perf_counter() - started, 3),
                "candidates": len(report.candidates),
                "paths": len(report.paths),
            }

            execution = window.execution_panel()
            started = time.perf_counter()
            execution._probe_total()
            probe_seconds = time.perf_counter() - started
            results["execution_probe"] = {
                "seconds": round(probe_seconds, 3),
                "total": execution.total(),
                "probe_child_started": execution._probe is not None,
                "report_shared": execution._report is not None,
            }

            target_row: int | None = None
            table = structure._candidates
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if (
                    item is not None
                    and item.data(_REPORT_INDEX_ROLE) is not None
                    and item.text() == args.record_path
                ):
                    target_row = row
                    break
            results["selected_candidate_row"] = target_row
            if target_row is None:
                raise RuntimeError(f"candidate {args.record_path!r} not found in the report")

            started = time.perf_counter()
            structure.select_candidate(target_row)
            _wait(
                app,
                lambda: structure.example_values() is not None
                or bool(structure.example_failure()),
                args.timeout,
                "Structure example values",
            )
            app.processEvents()
            results["structure_example_chain"] = {
                "seconds": round(time.perf_counter() - started, 3),
                "has_values": structure.example_values() is not None,
                "failure": structure.example_failure(),
            }

            fields = window.field_panel()
            fields.set_infer_types(True)
            started = time.perf_counter()
            fields.regenerate_from_candidate()
            _wait(
                app,
                lambda: not fields.is_regenerating(),
                args.timeout,
                "Fields regenerate",
            )
            app.processEvents()
            result = fields.result()
            results["fields_regenerate_infer_types"] = {
                "seconds": round(time.perf_counter() - started, 3),
                "message": fields.message_text(),
                "ok": bool(result is not None and result.ok),
                "report_shared": fields._report is not None,
            }

            execution_after = window.execution_panel()
            execution_after._probe_total()
            results["execution_total_after_selection"] = execution_after.total()
            results["desktop_workflow_sum_seconds"] = round(
                results["execution_probe"]["seconds"]
                + results["structure_analyze"]["seconds"]
                + results["structure_example_chain"]["seconds"]
                + results["fields_regenerate_infer_types"]["seconds"],
                3,
            )
            results["workflow_wall_seconds"] = round(
                time.perf_counter() - workflow_started, 3
            )
            window.close()
            app.processEvents()
            window = None
    finally:
        if window is not None:
            window.close()
            app.processEvents()
        CliProcess.start = original_start

    invocations = [
        {"argv": item["argv"], "subcommand": item["argv"][0] if item["argv"] else None}
        for item in recorded
    ]
    inspect_invocations = [item for item in invocations if item["subcommand"] == "inspect"]
    sample_invocations = [item for item in invocations if item["subcommand"] == "sample"]
    results["cli_invocations"] = invocations
    results["inspect_invocation_count"] = len(inspect_invocations)
    results["sample_invocation_count"] = len(sample_invocations)
    results["total_cli_invocation_count"] = len(invocations)
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
