"""A ranked candidate rendered as a runnable YAML config.

**The last step of ``inspect``, and the only one that produces something you can run.**
It turns "this path probably holds your records, and these are the fields its instances
expose" into the config :mod:`gigaxml.config` reads -- which means it is where an
inference from the ranking stage becomes a thing the extractor will believe.

That is worth stating plainly, because it is why the module is separate rather than
folded into the ranking. A wrong score costs a re-run of ``inspect``, which is cheap. A
wrong config costs a silent extraction against the wrong record path, which is not --
and the failure looks like empty output rather than like an error.

**Field types in here are proposals, and they are marked as such.** Each field's type
comes from :func:`~gigaxml.inspection.inference.infer_field_type`, which reads a
bounded sample. A sample is evidence, not a census, so the type written is the one the
sample supports and the user is expected to correct it -- which is why ``decimal`` is
never inferred, and why the config it produces is a starting point rather than an
answer.

The rendering itself lives in the parser-free
:func:`gigaxml.inspection.candidate_config.render_config`; this module keeps the
CLI-facing wrapper that also writes the nested-candidate warning to ``stderr``.
"""

from __future__ import annotations

import sys

from gigaxml.inspection.candidate_config import (
    candidate_container_fields,
    nested_warning,
    render_config,
)
from gigaxml.inspection.models import InspectionReport, _index_of

__all__ = ["generate_config"]


def generate_config(
    report: InspectionReport,
    *,
    candidate_index: int = 1,
    infer_types: bool = False,
) -> str:
    """Render a runnable YAML config for one candidate.

    Args:
        report: the report to draw from.
        candidate_index: 1-based index into ``report.candidates``.
        infer_types: sample-based type inference. Off by default: the default
            product is all ``string``, which is lossless.

    Returns:
        YAML text that :func:`gigaxml.config.load_config` accepts.

    Raises:
        InspectionError: there are no candidates, the index is out of range, or the
            candidate's path uses a prefix that means more than one URI.

    Note:
        The return value is the YAML text and **nothing else**. When the chosen
        candidate sits inside another one, a warning goes to ``stderr`` and a line is
        added to the YAML header -- neither is part of the return value, so a library
        caller cannot detect the case by looking at what comes back. Read
        :meth:`InspectionReport.nested_inside` for that; it is the structured signal,
        and the warning is a convenience for someone at a terminal.
    """
    text = render_config(report, candidate_index=candidate_index, infer_types=infer_types)
    candidate = report.candidates[candidate_index - 1]
    container = report.nested_inside(candidate)
    if container is not None:
        print(
            nested_warning(
                candidate_index,
                candidate.path,
                _index_of(report.candidates, container),
                container,
            ),
            file=sys.stderr,
        )
    containers = candidate_container_fields(report, candidate)
    if containers:
        print(
            f"note: field(s) {', '.join(containers)} of candidate {candidate_index} "
            f"({candidate.path}) point at a container element; extracting them "
            "concatenates descendant text with no separator -- use a leaf path such as "
            "manufacturer/name instead",
            file=sys.stderr,
        )
    return text
