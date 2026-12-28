"""Run-loop constants and status classification, without importing a parser.

These are the pieces of :mod:`gigaxml.run` and :mod:`gigaxml.cli_pkg.common` that
the desktop window and the CLI's argument parser need without loading ``lxml``:
the default artefact names, the progress cadence, the quarantinable exception
classes, and :func:`status_for`. :mod:`gigaxml.run` and
:mod:`gigaxml.cli_pkg.common` re-export them.
"""

from __future__ import annotations

from typing import Final

from gigaxml.errors import (
    FieldTypeError,
    MissingRequiredFieldError,
    RunInterruptedError,
)

__all__ = [
    "DEFAULT_REJECTION_FILENAME",
    "DEFAULT_RUN_REPORT_FILENAME",
    "PROGRESS_CHECK_EVERY",
    "PROGRESS_EVERY_DEFAULT",
    "QUARANTINABLE",
    "status_for",
]

#: File name of the rejection log, written beside the output file.
DEFAULT_REJECTION_FILENAME: Final = "rejected.jsonl"

#: File name of the machine-readable run report, written beside the output file.
DEFAULT_RUN_REPORT_FILENAME: Final = "run-report.json"

#: The errors that mean "this record is bad" rather than "this run is broken".
#:
#: Deliberately narrow. A ``RecordPathError`` means the config does not describe this
#: document, and a ``WriterError`` means the output is unusable -- neither is fixed by
#: skipping a record, and swallowing them would turn a misconfiguration into a run
#: that reports success and writes nothing.
QUARANTINABLE: Final = (FieldTypeError, MissingRequiredFieldError)

#: Records between progress checks when the reporter is deciding whether to emit.
PROGRESS_CHECK_EVERY: Final = 1000

#: Records between progress lines unless ``--progress-every`` says otherwise.
PROGRESS_EVERY_DEFAULT: Final = 20000


def status_for(error: BaseException | None) -> str:
    """The report's ``status``, from the error the run ended with.

    **Three values, and the third is the one this exists for.** A run that finished and a
    run that failed were already distinguishable. A run that was *stopped* is neither, and
    reporting it as ``ok`` would be the worst of the three -- a summary claiming a complete
    output from a run that produced half of one, which is exactly what the field exists to
    prevent. Reporting it as ``failed`` is not wrong in the way ``ok`` is, but it collapses
    two different things: a record that could not be converted is a problem with the data,
    while a signal is somebody deciding the run is no longer wanted.

    Dispatched on the class, never on the message. Matching wording is the one thing worse
    than not classifying, because it breaks the first time a message is reworded and looks
    like it still works.
    """
    if error is None:
        return "ok"
    if isinstance(error, RunInterruptedError):
        return "interrupted"
    return "failed"
