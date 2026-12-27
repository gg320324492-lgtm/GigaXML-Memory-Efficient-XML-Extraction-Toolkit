#!/usr/bin/env python3
"""Measure the desktop panels' real child-process latency, headless.

Uses Qt's offscreen platform and the real panels.  Each step waits for the panel's
own state to settle, so the numbers include the CLI child process, the panel pump
and the JSON/config read-back -- exactly what a user waits for.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]


def _wait(app: Any, predicate: Any, timeout: float) -> float:
    started = time.perf_counter()
    while not predicate() and time.perf_counter() - started < timeout:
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

    from gigaxml.gui.panels.execution import ExecutionPanel
    from gigaxml.gui.panels.fields import FieldConfigPanel
    from gigaxml.gui.panels.structure import StructurePanel

    app = QApplication.instance() or QApplication([])
    source = str((pathlib.Path(args.data_dir) / args.source).resolve())
    results: dict[str, Any] = {"source": source}

    execution = ExecutionPanel()
    execution._source.setText(source)
    execution._record_path.setText(args.record_path)
    started = time.perf_counter()
    execution._probe_total()
    _wait(app, lambda: execution.total() is not None, args.timeout)
    results["execution_probe"] = {
        "seconds": round(time.perf_counter() - started, 3),
        "total": execution.total(),
    }
    execution.shutdown()

    structure = StructurePanel()
    structure.set_document(source)
    started = time.perf_counter()
    structure.analyze()
    _wait(app, lambda: structure.report() is not None, args.timeout)
    report = structure.report()
    results["structure_analyze"] = {
        "seconds": round(time.perf_counter() - started, 3),
        "candidates": len(report.candidates) if report is not None else None,
    }

    started = time.perf_counter()
    structure._request_example_values(0)
    _wait(
        app,
        lambda: structure.example_values() is not None or bool(structure.example_failure()),
        args.timeout,
    )
    results["structure_example_chain"] = {
        "seconds": round(time.perf_counter() - started, 3),
        "has_values": structure.example_values() is not None,
        "failure": structure.example_failure(),
    }
    structure.shutdown()

    fields = FieldConfigPanel()
    fields.set_source(source)
    if report is not None and report.candidates:
        fields.set_candidate(report.candidates[0], 0)
    fields.set_infer_types(True)
    started = time.perf_counter()
    fields.regenerate_from_candidate()
    _wait(app, lambda: not fields.is_regenerating(), args.timeout)
    results["fields_regenerate_infer_types"] = {
        "seconds": round(time.perf_counter() - started, 3),
        "message": fields.message_text(),
    }
    fields.shutdown()

    results["desktop_workflow_sum_seconds"] = round(
        results["execution_probe"]["seconds"]
        + results["structure_analyze"]["seconds"]
        + results["structure_example_chain"]["seconds"]
        + results["fields_regenerate_infer_types"]["seconds"],
        3,
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
