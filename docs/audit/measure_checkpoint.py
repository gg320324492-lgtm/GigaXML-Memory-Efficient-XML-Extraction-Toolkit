#!/usr/bin/env python3
"""Measure checkpoint interruption and resume cost on a real document.

Starts a checkpointed extraction, kills it after the first committed part, then
runs ``--resume`` and records both wall times and the final manifest.  The kill is
deliberate: a completed checkpoint's ``--resume`` only validates and exits, which
would not measure the fast-forward.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "docs" / "audit" / "configs" / "six_fields.yaml"


def _env() -> dict[str, str]:
    env = dict(os.environ)
    src = str(REPO / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", default="s100.xml")
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_CONFIG)
    parser.add_argument("--checkpoint-every", type=int, default=100_000)
    args = parser.parse_args(argv)

    import psutil

    source = str((pathlib.Path(args.data_dir) / args.source).resolve())
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-checkpoint-audit-"))
    parts = work / "parts"
    base = [
        sys.executable,
        "-m",
        "gigaxml.cli",
        "extract",
        source,
        "-c",
        str(args.config),
        "-o",
        str(parts),
        "--format",
        "csv",
        "--checkpoint-every",
        str(args.checkpoint_every),
    ]
    results: dict[str, Any] = {"source": source, "checkpoint_every": args.checkpoint_every}
    try:
        started = time.perf_counter()
        process = subprocess.Popen(
            base,
            cwd=str(REPO),
            env=_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        manifest = parts / "checkpoint.json"
        killed = False
        while time.perf_counter() - started < 60:
            if manifest.is_file():
                try:
                    payload = json.loads(manifest.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    payload = {}
                if len(payload.get("parts", [])) >= 1 and not payload.get("complete"):
                    try:
                        parent = psutil.Process(process.pid)
                        for child in parent.children(recursive=True):
                            child.kill()
                        parent.kill()
                    except psutil.Error:
                        pass
                    killed = True
                    break
            if process.poll() is not None:
                break
            time.sleep(0.02)
        if not killed:
            process.kill()
        process.communicate(timeout=10)
        partial_seconds = time.perf_counter() - started
        partial_payload = json.loads(manifest.read_text(encoding="utf-8"))
        results["partial"] = {
            "killed": killed,
            "seconds": round(partial_seconds, 3),
            "exit_code": process.returncode,
            "parts": len(partial_payload.get("parts", [])),
            "records_consumed": partial_payload.get("records_consumed"),
        }

        started = time.perf_counter()
        resumed = subprocess.run(
            [*base, "--resume"],
            cwd=str(REPO),
            env=_env(),
            capture_output=True,
            text=True,
            timeout=120,
        )
        resume_seconds = time.perf_counter() - started
        final_payload = json.loads(manifest.read_text(encoding="utf-8"))
        results["resume"] = {
            "seconds": round(resume_seconds, 3),
            "exit_code": resumed.returncode,
            "stdout": resumed.stdout[:600],
            "stderr": resumed.stderr[:300],
            "parts": len(final_payload.get("parts", [])),
            "records_consumed": final_payload.get("records_consumed"),
            "complete": final_payload.get("complete"),
            "rows": [part.get("rows") for part in final_payload.get("parts", [])],
        }
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
