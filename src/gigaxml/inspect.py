"""Streaming structure inspection: what is in this document, in one bounded-memory pass.

The motivating case is a multi-gigabyte XML file nobody has a schema for. ``inspect``
answers "what is in here, and which element repeats often enough to be a record?" by
reading the whole document once and keeping **path-level counters**, never elements.

**Why the walk looks the way it does.** The record path is unknown, so ``iterparse(tag=...)``
is unavailable -- and a red line anyway: an element the parser never reports can never be
released, which made the naive reader's memory grow with the document (see
:mod:`gigaxml.parser.streaming`). The walk subscribes to ``("start", "end", "start-ns")``
with no tag filter, tracks the open-element stack for each path, and releases every element
the moment it ends.

**The path table is capped, and hitting the cap is reported.** At ten thousand paths the
table stops growing -- but says so with the further occurrences and a sample of what it did
not list. Silent truncation would look complete and be wrong.

**Candidate scoring is explainable by construction.** A score comes from two deterministic
statistics -- how often the element repeats under its parent, and how similar its instances'
sibling structures are -- and every candidate carries both as evidence. A bare leaf is not a
candidate: it repeats as often as its parent record and would tie with it.

**Where the code is.** The walk is in :mod:`gigaxml.inspection.scanner` and the ranking in
:mod:`gigaxml.inspection.candidates`; this module stays put because
``from gigaxml.inspect import inspect_document`` is a published import path used by the CLI,
the desktop panels and the benchmarks.

That split is the separation this module exists for. "/catalog/product occurred 2,000,000
times" is a measured fact; "this is probably the record path, score 0.98" is a heuristic
over that fact and can be wrong. :data:`gigaxml.inspection.models.FIELD_KINDS` says which is
which in the JSON, and the weights live next to the formula that applies them.

**Sampling is opt-in and labelled.** ``--infer-types`` samples the first 2,000 occurrences
of each path by default (``--infer-types-all`` samples all), keeps the per-slot and
per-document caps, and writes the range into the generated config. ``--sample-bytes`` and
``--sample-records`` stop at a boundary and mark the report ``preliminary: true`` /
``complete: false``; the default ``inspect`` remains a full pass with the same JSON schema.
"""

from __future__ import annotations

from typing import Final

from gigaxml.inspection.candidate_config import nested_warning, render_config
from gigaxml.inspection.candidates import (
    _CONSISTENCY_WEIGHT,
    _MIN_CANDIDATE_COUNT,
    _REPEAT_WEIGHT,
)
from gigaxml.inspection.config_generator import generate_config
from gigaxml.inspection.inference import infer_field_type
from gigaxml.inspection.models import (
    DEFAULT_VALUE_SAMPLE_RECORDS,
    FIELD_KINDS,
    Candidate,
    InspectionReport,
    PathEntry,
    ValueSample,
)
from gigaxml.inspection.scanner import DEFAULT_MAX_DEPTH, DEFAULT_MAX_PATHS, inspect_document

__all__ = [
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_PATHS",
    "DEFAULT_VALUE_SAMPLE_RECORDS",
    "FIELD_KINDS",
    "Candidate",
    "InspectionReport",
    "PathEntry",
    "ValueSample",
    "generate_config",
    "infer_field_type",
    "inspect_document",
    "nested_warning",
    "render_config",
]

#: The two scoring weights, and the minimum repeat count. **Re-exported rather than
#: moved**, because the scoring formula is the one thing in ``inspect`` a caller may
#: want to reproduce or argue with, and a constant nobody can reach is not an argument
#: waiting to happen. The formula itself is in :mod:`gigaxml.inspection.candidates`
#: and did not change by a character.
_REPEAT_WEIGHT: Final = _REPEAT_WEIGHT
_CONSISTENCY_WEIGHT: Final = _CONSISTENCY_WEIGHT
_MIN_CANDIDATE_COUNT: Final = _MIN_CANDIDATE_COUNT
