#!/usr/bin/env python3
"""Measure ``inspect --json`` with and without ``--infer-types``.

Runs each variant in a fresh CLI process, records wall time, stdout size and
stdout sha256, and checks whether the JSON payload differs.  Nothing here edits
product code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import statistics
import subprocess
import sys
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]


def _env() -> dict[str, str]:
    env = dict(os.environ)
    src = str(REPO / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _run(source: pathlib.Path, infer_types: bool) -> dict[str, Any]:
    command = [sys.executable, "-m", "gigaxml.cli", "inspect", str(source), "--json"]
    if infer_types:
        command.append("--infer-types")
    started = time.perf_counter()
    completed = subprocess.run(
        command,
        cwd=str(REPO),
        env=_env(),
        capture_output=True,
        check=False,
    )
    elapsed = time.perf_counter() - started
    return {
        "command": " ".join(command),
        "elapsed_seconds": round(elapsed, 3),
        "exit_code": completed.returncode,
        "stdout_bytes": len(completed.stdout),
        "stdout_sha256": hashlib.sha256(completed.stdout).hexdigest(),
        "stderr_bytes": len(completed.stderr),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", default="s100.xml")
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args(argv)

    source = pathlib.Path(args.data_dir) / args.source
    results: dict[str, Any] = {"source": str(source), "size_bytes": source.stat().st_size}
    for label, infer_types in (("plain", False), ("infer_types", True)):
        runs = [_run(source, infer_types) for _ in range(args.repeat)]
        results[label] = {
            "runs": runs,
            "median_seconds": round(statistics.median(run["elapsed_seconds"] for run in runs), 3),
            "stdout_bytes": runs[0]["stdout_bytes"],
            "stdout_sha256": runs[0]["stdout_sha256"],
        }
    results["payloads_identical"] = (
        results["plain"]["stdout_sha256"] == results["infer_types"]["stdout_sha256"]
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
