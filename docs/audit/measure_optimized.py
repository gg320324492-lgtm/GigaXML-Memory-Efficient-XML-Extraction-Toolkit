#!/usr/bin/env python3
"""Prototype single-core optimizations without touching product code.

The prototypes are deliberately small and local:

* ``FastAnchoredReader`` keeps the same cleanup discipline as
  ``StreamingRecordReader`` but replaces the per-start ``_matches`` call and the
  tag stack with a depth counter plus a mismatch-depth marker for anchored paths.
* ``fast_normalize_text`` adds a leaf fast path (``elem.text``) and falls back to
  the existing ``itertext`` rule whenever the element has children.

Run each mode in a fresh child process; compare the output hash with the baseline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "docs" / "audit" / "configs" / "six_fields.yaml"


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


def _make_fast_reader():
    from gigaxml.errors import RecordPathError
    from gigaxml.parser.streaming import StreamingRecordReader, _parser_options

    class FastAnchoredReader(StreamingRecordReader):
        def __iter__(self):
            from contextlib import ExitStack, closing

            from lxml import etree

            chain = self._spec.chain
            chain_len = len(chain)
            if not self._spec.anchored:
                yield from super().__iter__()
                return
            matched = 0
            record_depth = 0
            mismatch_depth = 0
            depth = 0
            with ExitStack() as owned:
                stream = self._open()
                if self._stream is None:
                    owned.enter_context(closing(stream))
                context = etree.iterparse(
                    stream,
                    events=("start", "end"),
                    **_parser_options(),
                )
                for event, elem in context:
                    if event == "start":
                        depth += 1
                        if record_depth == 0 and depth <= chain_len:
                            if elem.tag != chain[depth - 1] and mismatch_depth == 0:
                                mismatch_depth = depth
                            if depth == chain_len and mismatch_depth == 0:
                                record_depth = depth
                        continue
                    if record_depth == 0:
                        self._release(elem)
                    elif depth == record_depth:
                        record_depth = 0
                        matched += 1
                        yield elem
                        self._release(elem)
                    if mismatch_depth == depth:
                        mismatch_depth = 0
                    depth -= 1
            if matched == 0:
                mode = "root-anchored"
                raise RecordPathError(
                    f"record_path {self._record_path!r} matched 0 elements in {self._source} "
                    f"(resolved chain: {list(self._spec.chain)!r}, mode: {mode})."
                )

    return FastAnchoredReader


def _fast_normalize_text(elem: Any) -> str:
    if len(elem) == 0:
        return " ".join((elem.text or "").split())
    return " ".join("".join(elem.itertext()).split())


def _child(args: argparse.Namespace) -> int:
    import psutil

    from gigaxml.config import load_config
    from gigaxml.fields import extract_record
    from gigaxml.parser.streaming import StreamingRecordReader
    from gigaxml.run import consume_records
    from gigaxml.writers import create_writer

    config = load_config(args.config)
    source = pathlib.Path(args.source)
    if args.mode in {"normalize", "both"}:
        import gigaxml.fields as fields_module

        fields_module.normalize_text = _fast_normalize_text
    reader_class = _make_fast_reader() if args.mode in {"reader", "both"} else StreamingRecordReader
    process = psutil.Process()
    baseline = _rss_mb(process)
    started = time.perf_counter()
    if args.stage == "parse":
        records = sum(1 for _ in reader_class(source, config.record_path, config.namespaces or None))
        rows = 0
        output_bytes = None
    else:
        writer = create_writer(args.output, config.fields, output_format="csv")
        with writer:
            reader = reader_class(source, config.record_path, config.namespaces or None)
            stats = consume_records(reader, config, writer)
        records = stats.records_processed
        rows = writer.rows_written
        output_bytes = pathlib.Path(args.output).stat().st_size
    elapsed = time.perf_counter() - started
    peak = _peak_mb(process)
    output_hash = None
    if args.stage != "parse":
        output_hash = hashlib.sha256(pathlib.Path(args.output).read_bytes()).hexdigest()
    return _print(
        {
            "mode": args.mode,
            "stage": args.stage,
            "elapsed_seconds": round(elapsed, 3),
            "records": records,
            "rows": rows,
            "records_per_s": round(records / elapsed, 1) if elapsed > 0 else None,
            "baseline_mb": round(baseline, 2),
            "peak_mb": round(peak, 2),
            "delta_mb": round(max(0.0, peak - baseline), 2),
            "output_bytes": output_bytes,
            "output_sha256": output_hash,
        }
    )


def _print(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def _run_child(args: list[str]) -> dict[str, Any]:
    command = [sys.executable, str(pathlib.Path(__file__).resolve()), "_child", *args]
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


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "_child":
        child_parser = argparse.ArgumentParser()
        child_parser.add_argument("--source", required=True)
        child_parser.add_argument("--config", type=pathlib.Path, required=True)
        child_parser.add_argument("--mode", required=True)
        child_parser.add_argument("--stage", required=True)
        child_parser.add_argument("--output", required=True)
        return _child(child_parser.parse_args(argv[1:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--source", default="s100.xml")
    parser.add_argument("--config", type=pathlib.Path, default=DEFAULT_CONFIG)
    parser.add_argument("--modes", nargs="+", default=["baseline", "reader", "normalize", "both"])
    parser.add_argument("--stages", nargs="+", default=["parse", "write"])
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    source = pathlib.Path(args.data_dir) / args.source
    output_dir = pathlib.Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {"source": str(source)}
    for mode in args.modes:
        for stage in args.stages:
            output = output_dir / f"{mode}-{stage}.csv"
            child_args = [
                "--source",
                str(source),
                "--config",
                str(args.config),
                "--mode",
                mode,
                "--stage",
                stage,
                "--output",
                str(output),
            ]
            results[f"{mode}_{stage}"] = _run_child(child_args)
    return _print(results)


if __name__ == "__main__":
    raise SystemExit(main())
