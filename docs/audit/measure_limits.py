#!/usr/bin/env python3
"""Upper-bound experiments for the GigaXML first-principles audit.

Two families of measurements, each in a fresh process:

* ``lxml``: what lxml's C parser can do with and without the current reader's
  bounded-memory discipline, and what an optimistic direct extractor costs.
* ``parallel``: split a document at record boundaries, parse chunks in a process
  pool with a bounded streaming reader, and compare throughput, memory and output
  checksum with the sequential path.

Nothing here changes product code.  The chunk splitter is deliberately specific
to the generated ``/catalog/products/product`` fixture; the report discusses why a
general splitter needs namespace/DTD/encoding handling and is not a drop-in change.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import multiprocessing
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "docs" / "audit" / "configs" / "six_fields.yaml"
PARSER_OPTIONS = {
    "resolve_entities": False,
    "no_network": True,
    "load_dtd": False,
    "attribute_defaults": False,
    "huge_tree": False,
}
FIELDS = ("id", "type", "name", "category", "price", "manufacturer")
HEADER = ",".join(FIELDS) + "\n"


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


def _release(elem: Any) -> None:
    elem.clear(keep_tail=True)
    parent = elem.getparent()
    if parent is None:
        return
    while elem.getprevious() is not None:
        del parent[0]


def _direct_values(elem: Any) -> list[str]:
    manufacturer = elem.find("manufacturer/name")
    return [
        elem.get("id") or "",
        elem.get("type") or "",
        elem.findtext("name") or "",
        elem.findtext("category") or "",
        elem.findtext("price") or "",
        "" if manufacturer is None else (manufacturer.text or ""),
    ]


def _row_checksum(values: list[str]) -> str:
    return "\x1f".join(values)


def _child_lxml(args: argparse.Namespace) -> int:
    import psutil
    from lxml import etree

    from gigaxml.parser.streaming import StreamingRecordReader

    source = pathlib.Path(args.source)
    process = psutil.Process()
    baseline = _rss_mb(process)
    started = time.perf_counter()
    events = 0
    records = 0
    checksum = hashlib.sha256()
    output_bytes = None

    if args.experiment == "full_end_no_cleanup":
        context = etree.iterparse(source, events=("end",), **PARSER_OPTIONS)
        for _event, _elem in context:
            events += 1
    elif args.experiment in {"tag_filtered_clear", "tag_filtered_direct", "tag_filtered_direct_csv"}:
        context = etree.iterparse(source, events=("end",), tag="product", **PARSER_OPTIONS)
        writer = None
        handle = None
        if args.experiment == "tag_filtered_direct_csv":
            handle = pathlib.Path(args.output).open("w", encoding="utf-8", newline="")
            handle.write(HEADER)
            writer = csv.writer(handle)
        for _event, elem in context:
            events += 1
            records += 1
            if args.experiment != "tag_filtered_clear":
                values = _direct_values(elem)
                checksum.update((_row_checksum(values) + "\n").encode("utf-8"))
                if writer is not None:
                    writer.writerow(values)
            _release(elem)
        if handle is not None:
            handle.close()
            output_bytes = pathlib.Path(args.output).stat().st_size
    elif args.experiment in {"current_reader_direct", "current_reader_direct_csv"}:
        reader = StreamingRecordReader(source, "/catalog/products/product")
        writer = None
        handle = None
        if args.experiment == "current_reader_direct_csv":
            handle = pathlib.Path(args.output).open("w", encoding="utf-8", newline="")
            handle.write(HEADER)
            writer = csv.writer(handle)
        for elem in reader:
            records += 1
            values = _direct_values(elem)
            checksum.update((_row_checksum(values) + "\n").encode("utf-8"))
            if writer is not None:
                writer.writerow(values)
        if handle is not None:
            handle.close()
            output_bytes = pathlib.Path(args.output).stat().st_size
    else:
        raise SystemExit(f"unknown experiment {args.experiment!r}")

    elapsed = time.perf_counter() - started
    peak = _peak_mb(process)
    return _print(
        {
            "experiment": args.experiment,
            "source": str(source),
            "elapsed_seconds": round(elapsed, 3),
            "events": events,
            "records": records,
            "records_per_s": round(records / elapsed, 1) if elapsed > 0 else None,
            "sha256": checksum.hexdigest() if records else None,
            "baseline_mb": round(baseline, 2),
            "peak_mb": round(peak, 2),
            "delta_mb": round(max(0.0, peak - baseline), 2),
            "output_bytes": output_bytes,
        }
    )


class ChunkReader:
    """A bounded, non-loading stream over one byte range, wrapped in a synthetic root."""

    def __init__(self, path: pathlib.Path, start: int, end: int) -> None:
        self._file = path.open("rb")
        self._file.seek(start)
        self._left = end - start
        self._prefix = b"<root>"
        self._suffix = b"</root>"
        self._stage = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = 65536
        if size == 0:
            return b""
        out = bytearray()
        while len(out) < size:
            if self._stage == 0:
                take = self._prefix[: size - len(out)]
                out.extend(take)
                self._prefix = self._prefix[len(take) :]
                if not self._prefix:
                    self._stage = 1
            elif self._stage == 1:
                if self._left <= 0:
                    self._stage = 2
                    continue
                data = self._file.read(min(size - len(out), self._left))
                if not data:
                    self._left = 0
                    self._stage = 2
                    continue
                self._left -= len(data)
                out.extend(data)
            elif self._stage == 2:
                take = self._suffix[: size - len(out)]
                out.extend(take)
                self._suffix = self._suffix[len(take) :]
                if not self._suffix:
                    self._stage = 3
            else:
                break
        return bytes(out)

    def close(self) -> None:
        self._file.close()


def _find_record_boundaries(source: pathlib.Path) -> tuple[list[int], list[int]]:
    """Byte offsets of each product start and end (fixture-specific, exact)."""
    data = source.read_bytes()
    starts = [match.start() for match in re.finditer(rb"    <product ", data)]
    ends = [match.end() for match in re.finditer(rb"    </product>\n", data)]
    if len(starts) != len(ends):
        raise RuntimeError(f"unbalanced product boundaries: {len(starts)} starts, {len(ends)} ends")
    return starts, ends


def _chunk_tasks(
    starts: list[int], ends: list[int], workers: int
) -> list[tuple[int, int, int]]:
    total = len(starts)
    tasks = []
    for index in range(workers):
        first = total * index // workers
        last = total * (index + 1) // workers
        if first >= last:
            continue
        tasks.append((index, starts[first], ends[last - 1]))
    return tasks


def _worker(task: tuple[int, str, int, int, str, str]) -> dict[str, Any]:
    import psutil
    from lxml import etree

    index, source_text, start, end, mode, output_text = task
    process = psutil.Process()
    baseline = _rss_mb(process)
    started = time.perf_counter()
    reader = ChunkReader(pathlib.Path(source_text), start, end)
    context = etree.iterparse(reader, events=("end",), tag="product", **PARSER_OPTIONS)
    records = 0
    checksum = hashlib.sha256()
    handle = None
    writer = None
    if mode == "write":
        handle = pathlib.Path(output_text).open("w", encoding="utf-8", newline="")
        writer = csv.writer(handle)
    try:
        for _event, elem in context:
            records += 1
            values = _direct_values(elem)
            checksum.update((_row_checksum(values) + "\n").encode("utf-8"))
            if writer is not None:
                writer.writerow(values)
            _release(elem)
    finally:
        reader.close()
        if handle is not None:
            handle.close()
    elapsed = time.perf_counter() - started
    peak = _peak_mb(process)
    return {
        "index": index,
        "records": records,
        "sha256": checksum.hexdigest(),
        "elapsed_seconds": round(elapsed, 3),
        "baseline_mb": round(baseline, 2),
        "peak_mb": round(peak, 2),
        "delta_mb": round(max(0.0, peak - baseline), 2),
        "output": output_text if mode == "write" else None,
    }


def _tree_rss_mb(pid: int) -> float:
    import psutil

    try:
        parent = psutil.Process(pid)
        processes = [parent, *parent.children(recursive=True)]
    except psutil.Error:
        return 0.0
    total = 0.0
    for process in processes:
        try:
            total += process.memory_info().rss
        except psutil.Error:
            pass
    return total / (1 << 20)


def _child_parallel(args: argparse.Namespace) -> int:
    source = pathlib.Path(args.source)
    work = pathlib.Path(args.output)
    work.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    starts, ends = _find_record_boundaries(source)
    split_seconds = time.perf_counter() - started
    tasks = _chunk_tasks(starts, ends, args.workers)
    payloads = []
    for index, start, end in tasks:
        output = str(work / f"part-{index:03d}.csv")
        payloads.append((index, str(source), start, end, args.mode, output))

    peak = 0.0
    stop = threading.Event()

    def sample() -> None:
        nonlocal peak
        while not stop.is_set():
            peak = max(peak, _tree_rss_mb(os.getpid()))
            time.sleep(0.02)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    started_pool = time.perf_counter()
    context = multiprocessing.get_context("spawn")
    with context.Pool(processes=args.workers) as pool:
        results = pool.map(_worker, payloads)
    pool_seconds = time.perf_counter() - started_pool
    stop.set()
    sampler.join(timeout=1)

    merged_sha = None
    merged_bytes = None
    if args.mode == "write":
        merged = work / "merged.csv"
        with merged.open("wb") as target:
            target.write(HEADER.encode("utf-8"))
            for result in sorted(results, key=lambda item: item["index"]):
                target.write(pathlib.Path(result["output"]).read_bytes())
        merged_sha = hashlib.sha256(merged.read_bytes()).hexdigest()
        merged_bytes = merged.stat().st_size

    total_seconds = time.perf_counter() - started
    records = sum(result["records"] for result in results)
    return _print(
        {
            "workers": args.workers,
            "mode": args.mode,
            "source": str(source),
            "records": records,
            "split_seconds": round(split_seconds, 3),
            "pool_seconds": round(pool_seconds, 3),
            "total_seconds": round(total_seconds, 3),
            "records_per_s": round(records / total_seconds, 1) if total_seconds > 0 else None,
            "parent_tree_peak_mb": round(peak, 2),
            "worker_peak_mb": [result["peak_mb"] for result in results],
            "worker_peak_sum_mb": round(sum(result["peak_mb"] for result in results), 2),
            "worker_elapsed_seconds": [result["elapsed_seconds"] for result in results],
            "merged_sha256": merged_sha,
            "merged_bytes": merged_bytes,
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


def command_lxml(args: argparse.Namespace) -> int:
    source = pathlib.Path(args.data_dir) / args.source
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-limits-"))
    try:
        results: dict[str, Any] = {"source": str(source), "size_bytes": source.stat().st_size}
        for experiment in (
            "full_end_no_cleanup",
            "tag_filtered_clear",
            "tag_filtered_direct",
            "tag_filtered_direct_csv",
            "current_reader_direct",
            "current_reader_direct_csv",
        ):
            output = work / f"{experiment}.csv"
            child_args = [
                "--source",
                str(source),
                "--experiment",
                experiment,
                "--output",
                str(output),
            ]
            results[experiment] = _run_child("_child-lxml", child_args)
        return _print(results)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def command_parallel(args: argparse.Namespace) -> int:
    source = pathlib.Path(args.data_dir) / args.source
    work = pathlib.Path(tempfile.mkdtemp(prefix="gigaxml-parallel-"))
    try:
        results: dict[str, Any] = {"source": str(source), "size_bytes": source.stat().st_size}
        for mode in args.modes:
            for workers in args.workers:
                output = work / f"{mode}-{workers}"
                child_args = [
                    "--source",
                    str(source),
                    "--workers",
                    str(workers),
                    "--mode",
                    mode,
                    "--output",
                    str(output),
                ]
                results[f"{mode}_{workers}"] = _run_child("_child-parallel", child_args)
        return _print(results)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    lxml = subparsers.add_parser("lxml")
    lxml.add_argument("--data-dir", required=True)
    lxml.add_argument("--source", default="s100.xml")
    lxml.set_defaults(func=command_lxml)

    parallel = subparsers.add_parser("parallel")
    parallel.add_argument("--data-dir", required=True)
    parallel.add_argument("--source", default="s100.xml")
    parallel.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4, 8, 16])
    parallel.add_argument("--modes", nargs="+", default=["extract", "write"])
    parallel.set_defaults(func=command_parallel)

    child_lxml = subparsers.add_parser("_child-lxml")
    child_lxml.add_argument("--source", required=True)
    child_lxml.add_argument("--experiment", required=True)
    child_lxml.add_argument("--output", required=True)
    child_lxml.set_defaults(func=_child_lxml)

    child_parallel = subparsers.add_parser("_child-parallel")
    child_parallel.add_argument("--source", required=True)
    child_parallel.add_argument("--workers", type=int, required=True)
    child_parallel.add_argument("--mode", choices=["extract", "write"], required=True)
    child_parallel.add_argument("--output", required=True)
    child_parallel.set_defaults(func=_child_parallel)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
