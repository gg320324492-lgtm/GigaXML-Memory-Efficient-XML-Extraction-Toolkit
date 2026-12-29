"""The ``gigaxml inspect`` command: report a document's structure and propose record paths."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gigaxml.cli_pkg.common import is_stdin, open_source
from gigaxml.inspect import inspect_document, nested_warning, render_config
from gigaxml.inspection.cache import (
    cache_key,
    clear_cache,
    default_cache_dir,
    hash_source,
    load_cached_report,
    store_report,
)

__all__ = ["handle_inspect"]

_EXIT_USAGE = 2


def _resolve_cache_dir(args: argparse.Namespace) -> Path:
    if args.cache_dir is not None:
        return Path(args.cache_dir).expanduser()
    return default_cache_dir()


def _cache_dir_error(args: argparse.Namespace) -> bool:
    if args.cache_dir is not None and not args.cache_dir.strip():
        print("error: --cache-dir must not be empty", file=sys.stderr)
        return True
    return False


def handle_inspect(args: argparse.Namespace) -> int:
    """Handle ``gigaxml inspect``."""
    if args.clear_cache:
        if args.source is not None:
            print("error: --clear-cache cannot be combined with a source", file=sys.stderr)
            return _EXIT_USAGE
        if _cache_dir_error(args):
            return _EXIT_USAGE
        cache_dir = _resolve_cache_dir(args)
        try:
            removed, removed_bytes = clear_cache(cache_dir)
        except OSError as exc:
            print(f"error: cannot clear inspect cache at {cache_dir}: {exc}", file=sys.stderr)
            return 1
        print(f"cleared {removed} cache entries ({removed_bytes} bytes) from {cache_dir}")
        return 0
    if args.source is None:
        print("error: the following arguments are required: source", file=sys.stderr)
        return _EXIT_USAGE
    if _cache_dir_error(args):
        return _EXIT_USAGE

    infer_types = bool(args.infer_types or args.infer_types_all)
    value_sample_records = None if args.infer_types_all else args.infer_types_sample
    cache_enabled = bool(args.cache or args.cache_dir is not None)
    cache_dir = _resolve_cache_dir(args) if cache_enabled else None
    report = None
    key: dict[str, object] | None = None
    source_stat = None
    if cache_enabled and cache_dir is not None:
        if is_stdin(args.source):
            print("warning: inspect cache skipped for standard input", file=sys.stderr)
        else:
            source_path = Path(args.source)
            try:
                if source_path.exists() and not source_path.is_file():
                    print(
                        f"warning: inspect cache skipped for non-regular source {args.source!r}",
                        file=sys.stderr,
                    )
                elif source_path.is_file():
                    before = source_path.stat()
                    digest, size = hash_source(source_path)
                    after = source_path.stat()
                    if (
                        before.st_size == after.st_size == size
                        and before.st_mtime_ns == after.st_mtime_ns
                    ):
                        key = cache_key(
                            args.source,
                            digest,
                            size,
                            max_paths=args.max_paths,
                            max_depth=args.max_depth,
                            collect_values=infer_types,
                            value_sample_records=value_sample_records,
                            sample_bytes=args.sample_bytes,
                            sample_records=args.sample_records,
                        )
                        report = load_cached_report(cache_dir, key)
                        source_stat = after
                    else:
                        key = None
            except OSError:
                report = None
                key = None

    if report is None:
        report = inspect_document(
            open_source(args.source),
            max_paths=args.max_paths,
            max_depth=args.max_depth,
            collect_values=infer_types,
            value_sample_records=value_sample_records,
            sample_bytes=args.sample_bytes,
            sample_records=args.sample_records,
        )
        if cache_enabled and cache_dir is not None and key is not None and source_stat is not None:
            try:
                after_inspect = Path(args.source).stat()
                if (
                    after_inspect.st_size == source_stat.st_size
                    and after_inspect.st_mtime_ns == source_stat.st_mtime_ns
                ):
                    store_report(cache_dir, key, report)
            except OSError:
                pass

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.to_text())

    if args.generate_config is not None:
        text = render_config(
            report,
            candidate_index=args.candidate,
            infer_types=infer_types,
        )
        candidate = report.candidates[args.candidate - 1]
        container = report.nested_inside(candidate)
        if container is not None:
            container_index = next(
                (
                    index
                    for index, other in enumerate(report.candidates, start=1)
                    if other.path == container
                ),
                0,
            )
            print(
                nested_warning(args.candidate, candidate.path, container_index, container),
                file=sys.stderr,
            )
        target = Path(args.generate_config)
        target.write_text(text, encoding="utf-8")
        # On stderr so that --json output on stdout stays parseable.
        print(
            f"wrote a config for candidate {args.candidate} ({candidate.path}) to {target}",
            file=sys.stderr,
        )
    return 0
