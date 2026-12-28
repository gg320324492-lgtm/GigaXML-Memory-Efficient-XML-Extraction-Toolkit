#!/usr/bin/env python3
"""Measure the web workbench's API and job latency on a real document.

The server is the real stdlib ``Workbench`` with a temporary state directory and
loopback port.  Jobs are real CLI child processes, exactly as the browser drives
them.  The desktop side is measured through the same CLI commands the panels
spawn; the report cites the panel call sites separately.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import statistics
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "docs" / "audit" / "configs" / "six_fields.yaml"


def _env() -> dict[str, str]:
    import os

    env = dict(os.environ)
    src = str(REPO / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _request(
    base: str, token: str, method: str, path: str, body: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any], float]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={
            "X-GigaXML-Token": token,
            "Content-Type": "application/json",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, payload, time.perf_counter() - started
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read().decode("utf-8"))
        return exc.code, payload, time.perf_counter() - started


def _wait_job(
    base: str, token: str, job_id: str, *, timeout: float = 120.0
) -> tuple[dict[str, Any], float, list[float]]:
    started = time.perf_counter()
    polls: list[float] = []
    while time.perf_counter() - started < timeout:
        status, payload, elapsed = _request(base, token, "GET", f"/api/jobs/{job_id}")
        polls.append(elapsed)
        if status == 200 and not payload.get("active"):
            return payload, time.perf_counter() - started, polls
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} did not finish in {timeout}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", default="s100.xml")
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_CONFIG)
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args(argv)

    import yaml

    from gigaxml.web.server import create_server

    source = (pathlib.Path(args.data_dir) / args.source).resolve()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    state_dir = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-web-audit-"))
    out_dir = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-web-out-"))
    server, workbench = create_server(
        "127.0.0.1",
        0,
        state_dir=state_dir,
        static_dir=REPO / "web" / "static" / "dist",
    )
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base = f"http://{host}:{port}"
    token = workbench.token
    results: dict[str, Any] = {"source": str(source), "base": base}
    try:
        _, state, elapsed = _request(base, token, "GET", "/api/state")
        results["state"] = {"seconds": round(elapsed, 4), "recent": len(state.get("recent", []))}
        _, opened, elapsed = _request(base, token, "POST", "/api/open", {"path": str(source)})
        results["open"] = {"seconds": round(elapsed, 4), "size_bytes": opened.get("size_bytes")}

        inspect_runs = []
        report = None
        for _ in range(args.repeat):
            _, started, start_elapsed = _request(
                base, token, "POST", "/api/inspect", {"path": str(source)}
            )
            job, wait_elapsed, polls = _wait_job(base, token, started["job_id"])
            inspect_runs.append(
                {
                    "start_seconds": round(start_elapsed, 4),
                    "total_seconds": round(start_elapsed + wait_elapsed, 3),
                    "poll_median_ms": round(statistics.median(polls) * 1000, 2),
                    "report_candidates": len((job.get("report") or {}).get("candidates", [])),
                }
            )
            report = job.get("report")
        results["inspect"] = {
            "runs": inspect_runs,
            "median_total_seconds": round(
                statistics.median(run["total_seconds"] for run in inspect_runs), 3
            ),
        }

        sample_runs = []
        for _ in range(args.repeat):
            _, sample, elapsed = _request(
                base,
                token,
                "POST",
                "/api/sample",
                {"source": str(source), "config": config, "limit": 20},
            )
            sample_runs.append(
                {
                    "seconds": round(elapsed, 3),
                    "rows": len(sample.get("rows", [])),
                    "written": sample.get("written"),
                }
            )
        results["sample"] = {
            "runs": sample_runs,
            "median_seconds": round(statistics.median(run["seconds"] for run in sample_runs), 3),
        }

        candidate = (report or {}).get("candidates", [{}])[0]
        _, generated, elapsed = _request(
            base, token, "POST", "/api/configs/generate", {"candidate": candidate}
        )
        results["configs_generate"] = {
            "seconds": round(elapsed, 4),
            "fields": len((generated.get("config") or {}).get("fields", {})),
        }

        extract_runs = []
        for index in range(args.repeat):
            output_name = f"audit-{index}.csv"
            _, started, start_elapsed = _request(
                base,
                token,
                "POST",
                "/api/extract",
                {
                    "source": str(source),
                    "config": config,
                    "out_dir": str(out_dir),
                    "output_name": output_name,
                    "format": "csv",
                    "batch_size": 5000,
                    "total": candidate.get("count"),
                },
            )
            job, wait_elapsed, polls = _wait_job(base, token, started["job_id"])
            output = pathlib.Path(started["output"])
            extract_runs.append(
                {
                    "start_seconds": round(start_elapsed, 4),
                    "total_seconds": round(start_elapsed + wait_elapsed, 3),
                    "poll_median_ms": round(statistics.median(polls) * 1000, 2),
                    "rows": (job.get("report") or {}).get("rows"),
                    "output_bytes": output.stat().st_size if output.exists() else None,
                    "state": job.get("state"),
                }
            )
        results["extract"] = {
            "runs": extract_runs,
            "median_total_seconds": round(
                statistics.median(run["total_seconds"] for run in extract_runs), 3
            ),
        }
        return _print(results)
    finally:
        server.shutdown()
        server.server_close()
        workbench.jobs.shutdown()
        thread.join(timeout=2)
        shutil.rmtree(state_dir, ignore_errors=True)
        shutil.rmtree(out_dir, ignore_errors=True)


def _print(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
