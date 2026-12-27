#!/usr/bin/env python3
"""Reproducible measurements for the GigaXML first-principles audit.

The script never edits product code.  It runs each measurement in a fresh child
process so ``PeakWorkingSetSize`` belongs to that measurement and not to an
earlier one.  Run it with the project's Python 3.11+ interpreter and
``PYTHONPATH=src`` (or an editable install).

Examples::

    python docs/audit/measure_pipeline.py baseline --data-dir E:/.../data
    python docs/audit/measure_pipeline.py formats  --data-dir E:/.../data
    python docs/audit/measure_pipeline.py inspect  --data-dir E:/.../data
    python docs/audit/measure_pipeline.py profile  --data-dir E:/.../data
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import pathlib
import pstats
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "docs" / "audit" / "configs" / "six_fields.yaml"
DEFAULT_ONE_FIELD = REPO / "docs" / "audit" / "configs" / "one_field.yaml"


def _env() -> dict[str, str]:
    env = dict(os.environ)
    src = str(REPO / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _peak_mb(process: Any) -> float:
    info = process.memory_info()
    peak = getattr(info, "peak_wset", None)
    return (peak if peak is not None else info.rss) / (1 << 20)


def _rss_mb(process: Any) -> float:
    return process.memory_info().rss / (1 << 20)


def _tree_rss_mb(pid: int) -> float:
    import psutil

    try:
        parent = psutil.Process(pid)
        processes = [parent, *parent.children(recursive=True)]
    except psutil.Error:
        return 0.0
    total = 0
    for process in processes:
        try:
            total += process.memory_info().rss
        except psutil.Error:
            pass
    return total / (1 << 20)


def _run_cli(args: list[str], *, timeout: int = 600) -> dict[str, Any]:
    command = [sys.executable, "-m", "gigaxml.cli", *args]
    started = time.perf_counter()
    # Files rather than pipes: `inspect --json` writes several megabytes, and a
    # parent that samples RSS without draining a pipe deadlocks once the pipe fills.
    with tempfile.TemporaryDirectory(prefix="gigaxml-cli-") as directory:
        stdout_path = pathlib.Path(directory) / "stdout.txt"
        stderr_path = pathlib.Path(directory) / "stderr.txt"
        with stdout_path.open("wb") as stdout_file, stderr_path.open("wb") as stderr_file:
            process = subprocess.Popen(
                command,
                cwd=str(REPO),
                env=_env(),
                stdout=stdout_file,
                stderr=stderr_file,
            )
            peak = 0.0
            while process.poll() is None:
                peak = max(peak, _tree_rss_mb(process.pid))
                time.sleep(0.01)
            process.wait(timeout=timeout)
        elapsed = time.perf_counter() - started
        stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
        stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    return {
        "command": " ".join(command),
        "elapsed_seconds": round(elapsed, 3),
        "peak_tree_rss_mb": round(peak, 2),
        "exit_code": process.returncode,
        "stdout_bytes": len(stdout.encode("utf-8")),
        "stderr_bytes": len(stderr.encode("utf-8")),
        "stdout_head": stdout[:300],
        "stderr_head": stderr[:300],
    }


def _child_stage(args: argparse.Namespace) -> int:
    import psutil

    from gigaxml.config import load_config
    from gigaxml.fields import extract_record
    from gigaxml.parser.streaming import StreamingRecordReader
    from gigaxml.run import consume_records
    from gigaxml.writers import create_writer

    config = load_config(args.config)
    source = pathlib.Path(args.source)
    process = psutil.Process()
    baseline = _rss_mb(process)
    started = time.perf_counter()
    rows = 0
    records = 0
    checksum = 0
    output_bytes = None

    if args.stage == "parse":
        reader = StreamingRecordReader(source, config.record_path, config.namespaces or None)
        for _record in reader:
            records += 1
    elif args.stage == "extract":
        reader = StreamingRecordReader(source, config.record_path, config.namespaces or None)
        for record in reader:
            result = extract_record(record, config.fields)
            checksum += len(result.values)
            records += 1
    elif args.stage == "write":
        writer = create_writer(
            args.output,
            config.fields,
            batch_size=args.batch_size,
            output_format=args.format,
        )
        with writer:
            reader = StreamingRecordReader(source, config.record_path, config.namespaces or None)
            stats = consume_records(reader, config, writer)
        records = stats.records_processed
        rows = writer.rows_written
        output_bytes = pathlib.Path(args.output).stat().st_size
    else:
        raise SystemExit(f"unknown stage {args.stage!r}")

    elapsed = time.perf_counter() - started
    peak = _peak_mb(process)
    return _print(
        {
            "stage": args.stage,
            "source": str(source),
            "config": str(args.config),
            "format": args.format,
            "batch_size": args.batch_size,
            "elapsed_seconds": round(elapsed, 3),
            "records": records,
            "rows": rows,
            "checksum": checksum,
            "records_per_s": round(records / elapsed, 1) if elapsed > 0 else None,
            "baseline_mb": round(baseline, 2),
            "peak_mb": round(peak, 2),
            "delta_mb": round(max(0.0, peak - baseline), 2),
            "output_bytes": output_bytes,
        }
    )


def _child_writer_only(args: argparse.Namespace) -> int:
    import psutil

    from gigaxml.config import load_config
    from gigaxml.fields import extract_record
    from gigaxml.parser.streaming import StreamingRecordReader
    from gigaxml.writers import create_writer

    config = load_config(args.config)
    source = pathlib.Path(args.source)
    reader = StreamingRecordReader(source, config.record_path, config.namespaces or None)
    rows: list[dict[str, object]] = []
    for index, record in enumerate(reader):
        if index >= args.rows:
            break
        rows.append(extract_record(record, config.fields).values)

    process = psutil.Process()
    baseline = _rss_mb(process)
    started = time.perf_counter()
    writer = create_writer(
        args.output,
        config.fields,
        batch_size=args.batch_size,
        output_format=args.format,
    )
    with writer:
        writer.write_all(rows)
    elapsed = time.perf_counter() - started
    peak = _peak_mb(process)
    return _print(
        {
            "stage": "writer-only",
            "format": args.format,
            "rows": len(rows),
            "batch_size": args.batch_size,
            "elapsed_seconds": round(elapsed, 3),
            "rows_per_s": round(len(rows) / elapsed, 1) if elapsed > 0 else None,
            "baseline_mb": round(baseline, 2),
            "peak_mb": round(peak, 2),
            "delta_mb": round(max(0.0, peak - baseline), 2),
            "output_bytes": pathlib.Path(args.output).stat().st_size,
        }
    )


def _child_profile(args: argparse.Namespace) -> int:
    from gigaxml.config import load_config
    from gigaxml.parser.streaming import StreamingRecordReader
    from gigaxml.run import consume_records
    from gigaxml.writers import create_writer

    config = load_config(args.config)
    source = pathlib.Path(args.source)
    profiler = cProfile.Profile()
    started = time.perf_counter()
    profiler.enable()
    writer = create_writer(args.output, config.fields, output_format=args.format)
    with writer:
        reader = StreamingRecordReader(source, config.record_path, config.namespaces or None)
        stats = consume_records(reader, config, writer)
    profiler.disable()
    elapsed = time.perf_counter() - started
    stream = io.StringIO()
    pstats.Stats(profiler, stream=stream).sort_stats("tottime").print_stats(25)
    cumulative = io.StringIO()
    pstats.Stats(profiler, stream=cumulative).sort_stats("cumulative").print_stats(25)
    return _print(
        {
            "stage": "profile",
            "elapsed_seconds": round(elapsed, 3),
            "records": stats.records_processed,
            "rows": writer.rows_written,
            "top_tottime": stream.getvalue(),
            "top_cumulative": cumulative.getvalue(),
        }
    )


def _print(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def _run_child(mode: str, args: list[str]) -> dict[str, Any]:
    command = [sys.executable, str(pathlib.Path(__file__).resolve()), mode, *args]
    completed = subprocess.run(
        command,
        cwd=str(REPO),
        env=_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"child failed ({completed.returncode}): {' '.join(command)}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return json.loads(completed.stdout)


def _median(values: list[float]) -> float:
    return round(statistics.median(values), 3)


def command_baseline(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir)
    source = data_dir / args.source
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-audit-"))
    results: dict[str, Any] = {"source": str(source), "size_bytes": source.stat().st_size}
    try:
        for stage in ("parse", "extract", "write"):
            runs = []
            for repeat in range(args.repeat):
                output = work / f"{stage}-{repeat}.{args.format}"
                child_args = [
                    "--source",
                    str(source),
                    "--config",
                    str(args.config),
                    "--stage",
                    stage,
                    "--format",
                    args.format,
                    "--batch-size",
                    str(args.batch_size),
                    "--output",
                    str(output),
                ]
                runs.append(_run_child("_child-stage", child_args))
            results[stage] = {
                "runs": runs,
                "median_seconds": _median([run["elapsed_seconds"] for run in runs]),
                "median_records_per_s": _median(
                    [run["records_per_s"] for run in runs if run["records_per_s"] is not None]
                ),
                "median_peak_mb": _median([run["peak_mb"] for run in runs]),
                "median_delta_mb": _median([run["delta_mb"] for run in runs]),
            }
        results["cli_extract"] = _run_cli(
            [
                "extract",
                str(source),
                "-c",
                str(args.config),
                "-o",
                str(work / f"cli.{args.format}"),
                "--format",
                args.format,
            ]
        )
        results["cli_extract"]["output_bytes"] = (work / f"cli.{args.format}").stat().st_size
        return _print(results)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def command_formats(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir)
    source = data_dir / args.source
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-audit-"))
    results: dict[str, Any] = {"source": str(source), "size_bytes": source.stat().st_size}
    try:
        for output_format in ("csv", "jsonl", "parquet"):
            runs = []
            for repeat in range(args.repeat):
                output = work / f"full-{output_format}-{repeat}.{output_format}"
                child_args = [
                    "--source",
                    str(source),
                    "--config",
                    str(args.config),
                    "--stage",
                    "write",
                    "--format",
                    output_format,
                    "--batch-size",
                    str(args.batch_size),
                    "--output",
                    str(output),
                ]
                runs.append(_run_child("_child-stage", child_args))
            results[f"full_{output_format}"] = {
                "runs": runs,
                "median_seconds": _median([run["elapsed_seconds"] for run in runs]),
                "median_records_per_s": _median(
                    [run["records_per_s"] for run in runs if run["records_per_s"] is not None]
                ),
                "median_peak_mb": _median([run["peak_mb"] for run in runs]),
                "median_delta_mb": _median([run["delta_mb"] for run in runs]),
                "output_bytes": runs[0]["output_bytes"],
            }
        for output_format in ("csv", "jsonl", "parquet"):
            output = work / f"writer-{output_format}.{output_format}"
            child_args = [
                "--source",
                str(source),
                "--config",
                str(args.config),
                "--format",
                output_format,
                "--batch-size",
                str(args.batch_size),
                "--rows",
                str(args.writer_rows),
                "--output",
                str(output),
            ]
            results[f"writer_only_{output_format}"] = _run_child("_child-writer-only", child_args)
        return _print(results)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def command_inspect(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir)
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-audit-"))
    results: dict[str, Any] = {}
    try:
        for name in args.sources:
            source = data_dir / name
            runs = []
            for repeat in range(args.repeat):
                runs.append(_run_cli(["inspect", str(source), "--json"]))
            results[f"inspect_{name}"] = {
                "runs": runs,
                "median_seconds": _median([run["elapsed_seconds"] for run in runs]),
                "median_peak_tree_rss_mb": _median([run["peak_tree_rss_mb"] for run in runs]),
                "stdout_bytes": runs[0]["stdout_bytes"],
            }
            sample_output = work / f"sample-{name}.csv"
            sample_runs = []
            for repeat in range(args.repeat):
                sample_runs.append(
                    _run_cli(
                        [
                            "sample",
                            str(source),
                            "-c",
                            str(args.config),
                            "-n",
                            str(args.sample_limit),
                            "-o",
                            str(sample_output),
                        ]
                    )
                )
            results[f"sample_{name}"] = {
                "runs": sample_runs,
                "median_seconds": _median([run["elapsed_seconds"] for run in sample_runs]),
                "median_peak_tree_rss_mb": _median(
                    [run["peak_tree_rss_mb"] for run in sample_runs]
                ),
                "output_bytes": sample_output.stat().st_size if sample_output.exists() else None,
            }
        version_runs = [_run_cli(["--version"]) for _ in range(args.repeat)]
        results["version"] = {
            "runs": version_runs,
            "median_seconds": _median([run["elapsed_seconds"] for run in version_runs]),
        }
        return _print(results)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def command_profile(args: argparse.Namespace) -> int:
    data_dir = pathlib.Path(args.data_dir)
    source = data_dir / args.source
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-audit-"))
    try:
        output = work / f"profile.{args.format}"
        child_args = [
            "--source",
            str(source),
            "--config",
            str(args.config),
            "--format",
            args.format,
            "--output",
            str(output),
        ]
        return _print(_run_child("_child-profile", child_args))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--data-dir", required=True)
        sub.add_argument("--source", default="s100.xml")
        sub.add_argument("--config", type=pathlib.Path, default=DEFAULT_CONFIG)
        sub.add_argument("--format", default="csv", choices=["csv", "jsonl", "parquet"])
        sub.add_argument("--batch-size", type=int, default=5000)
        sub.add_argument("--repeat", type=int, default=3)

    baseline = subparsers.add_parser("baseline")
    add_common(baseline)
    baseline.set_defaults(func=command_baseline)

    formats = subparsers.add_parser("formats")
    add_common(formats)
    formats.add_argument("--writer-rows", type=int, default=50_000)
    formats.set_defaults(func=command_formats)

    inspect = subparsers.add_parser("inspect")
    add_common(inspect)
    inspect.add_argument("--sources", nargs="+", default=["s10.xml", "s100.xml"])
    inspect.add_argument("--sample-limit", type=int, default=20)
    inspect.set_defaults(func=command_inspect)

    profile = subparsers.add_parser("profile")
    add_common(profile)
    profile.set_defaults(func=command_profile)

    for name, function in (
        ("_child-stage", _child_stage),
        ("_child-writer-only", _child_writer_only),
        ("_child-profile", _child_profile),
    ):
        child = subparsers.add_parser(name)
        child.add_argument("--source", required=True)
        child.add_argument("--config", type=pathlib.Path, required=True)
        child.add_argument("--format", default="csv", choices=["csv", "jsonl", "parquet"])
        child.add_argument("--batch-size", type=int, default=5000)
        child.add_argument("--output", required=True)
        child.add_argument("--stage", default="write")
        child.add_argument("--rows", type=int, default=50_000)
        child.set_defaults(func=function)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
