"""Reading ``inspect --json``. Pure functions, no Qt, no I/O.

The JSON is a contract; the wording of the warnings on stderr is not. This module reads
the former and never the latter -- a panel that scraped "shadowed" out of a warning would
break the first time somebody improved the sentence.

The model and parser now live in the parser-free
:mod:`gigaxml.inspection.report` so the web workbench, the desktop panels and the tests
share one implementation. This module is the desktop's import path and re-exports the
same names.
"""

from __future__ import annotations

from gigaxml.inspection.report import (
    Candidate,
    InspectReport,
    PathEntry,
    ValueSample,
    parse_report,
    paths_to_csv,
)

__all__ = [
    "Candidate",
    "InspectReport",
    "PathEntry",
    "ValueSample",
    "parse_report",
    "paths_to_csv",
]
