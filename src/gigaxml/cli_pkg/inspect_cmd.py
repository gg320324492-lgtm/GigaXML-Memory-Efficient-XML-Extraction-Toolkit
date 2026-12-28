"""The ``gigaxml inspect`` command: report a document's structure and propose record paths."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gigaxml.cli_pkg.common import open_source
from gigaxml.inspect import inspect_document, nested_warning, render_config

__all__ = ["handle_inspect"]


def handle_inspect(args: argparse.Namespace) -> int:
    """Handle ``gigaxml inspect``."""
    infer_types = bool(args.infer_types or args.infer_types_all)
    report = inspect_document(
        open_source(args.source),
        max_paths=args.max_paths,
        max_depth=args.max_depth,
        collect_values=infer_types,
        value_sample_records=None if args.infer_types_all else args.infer_types_sample,
        sample_bytes=args.sample_bytes,
        sample_records=args.sample_records,
    )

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
            f"wrote a config for candidate {args.candidate} "
            f"({candidate.path}) to {target}",
            file=sys.stderr,
        )
    return 0
