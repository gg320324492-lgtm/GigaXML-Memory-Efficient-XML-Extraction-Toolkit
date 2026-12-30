"""What the web workbench remembers, and the rules it applies before starting a run.

**The stores are the desktop window's, not a second copy.** Recent documents, saved
configs, preferences and job history are the Qt-free classes in :mod:`gigaxml.workbench`
(``RecentFiles``, ``ConfigLibrary``, ``SettingsStore``, ``JobHistory``) pointed at the
same per-user state directory. A document opened in the browser is in the window's recent
list, and a config saved in one is loadable in the other.

**The config is YAML, and this module is the only place that touches it.** The CLI's own
loader lives in :mod:`gigaxml.config`, which imports the parser module -- and the web
process must not load a parser. So the rules from ``CONFIG-FORMAT.md`` are restated here
for the shape the fields page edits (record, namespaces, fields, on_error, schema) and the
CLI remains the authority on whether a run starts: a config this module accepts is still
checked by the child process, and a config it refuses never reaches the child.

**Nothing here parses XML.** ``looks_like_document`` and ``describe`` stat a path; the
history is read from the CLI's own ``run-report.json``; a sample is read back from the
CSV the CLI wrote. The document itself is only ever opened by the child process.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gigaxml import __version__
from gigaxml.config_shape import (
    ConfigValidationError,
    normalize_config,
    parse_config_text,
    render_config_yaml,
)
from gigaxml.errors import InspectionError
from gigaxml.field_shape import FieldType
from gigaxml.inspection import candidate_config
from gigaxml.run_shape import DEFAULT_REJECTION_FILENAME, DEFAULT_RUN_REPORT_FILENAME
from gigaxml.workbench.document_info import describe, looks_like_document
from gigaxml.workbench.job_history import HistoryEntry, JobHistory
from gigaxml.workbench.recent_files import RecentFiles, default_state_dir
from gigaxml.workbench.saved_configs import ConfigLibrary
from gigaxml.workbench.settings import (
    DEFAULTS,
    FORMATS,
    LANGUAGES,
    ON_ERROR,
    THEMES,
    SettingsStore,
)

__all__ = [
    "FIELD_TYPES",
    "HISTORY_FILE_NAME",
    "RECENT_FILES_NAME",
    "SETTINGS_FILE_NAME",
    "TEMP_PREFIX",
    "ApiError",
    "ConfigValidationError",
    "Workspace",
    "make_temp_config",
    "make_temp_dir",
    "remove_temp_dir",
    "remove_temp_file",
    "render_candidate_config",
]

#: The state file names the desktop window uses (``gigaxml.gui.main_window``). Written out
#: rather than imported because that module imports PySide6, which the web process must
#: not need.
RECENT_FILES_NAME = "recent_files.json"
SETTINGS_FILE_NAME = "settings.json"
HISTORY_FILE_NAME = "job_history.json"

#: Every temporary file and directory the web workbench creates starts with this. The
#: cleanup helpers refuse anything else, so a bad argument cannot delete a user's file.
TEMP_PREFIX = "gigaxml-webui-"

#: The CLI's default run-report name, shared with the parser-free run-shape module.
RUN_REPORT_NAME = DEFAULT_RUN_REPORT_FILENAME

#: Default files the CLI writes beside the output. A single-file run may not use one of
#: these as its output name: the report or rejection log would overwrite the output (or
#: the other way round) before the job finished.
_RESERVED_OUTPUT_NAMES = frozenset(
    {DEFAULT_REJECTION_FILENAME.casefold(), DEFAULT_RUN_REPORT_FILENAME.casefold()}
)

#: The field types ``CONFIG-FORMAT.md`` accepts, derived from the shared enum.
FIELD_TYPES = tuple(member.value for member in FieldType)

#: The largest batch size the CLI accepts (``gigaxml.workbench.settings.MAX_BATCH_SIZE``).
_MAX_BATCH_SIZE = 10_000_000


class ApiError(Exception):
    """An error the HTTP layer turns into a JSON response with ``status``."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# -- temporary files ---------------------------------------------------------


def make_temp_config(text: str) -> Path:
    """Write ``text`` to a fresh ``gigaxml-webui-*.yaml`` file and return its path."""
    handle, name = tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=".yaml")
    os.close(handle)
    target = Path(name)
    target.write_text(text, encoding="utf-8")
    return target


def remove_temp_file(path: Path | str | None) -> bool:
    """Remove one temporary file, and only one this package made.

    The prefix guard is the point: a cleanup helper that deletes whatever path it is
    handed is one bad argument away from deleting something that was not its to delete.
    """
    if path is None:
        return False
    target = Path(path)
    if not target.name.startswith(TEMP_PREFIX):
        return False
    if not target.is_file():
        return False
    try:
        target.unlink()
    except OSError:
        return False
    return True


def make_temp_dir() -> Path:
    """A fresh ``gigaxml-webui-*`` directory for one preview's output."""
    return Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))


def remove_temp_dir(path: Path | str | None) -> bool:
    """Remove one temporary directory, and only one this package made."""
    if path is None:
        return False
    target = Path(path)
    if not target.name.startswith(TEMP_PREFIX):
        return False
    if not target.is_dir():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return True


# -- config validation -------------------------------------------------------


def config_from_candidate(
    candidate: object,
    *,
    paths: object | None = None,
) -> tuple[dict[str, object], list[str]]:
    """A runnable config for one candidate from an ``inspect --json`` report.

    Delegates the field naming, ordering and validation to the shared parser-free
    :func:`gigaxml.inspection.candidate_config.config_from_candidate` and
    :func:`gigaxml.config_shape.normalize_config`, so the web workbench, the CLI and
    the desktop produce the same config and the same error messages. ``paths`` is the
    report's path table when the caller has it, so container fields can be warned
    about instead of silently concatenating descendant text.
    """
    try:
        payload, warnings = candidate_config.config_from_candidate(
            candidate,
            paths=paths if isinstance(paths, (list, tuple)) else None,
        )
        return normalize_config(payload), warnings
    except InspectionError as exc:
        raise ConfigValidationError(str(exc)) from exc


def render_candidate_config(
    candidate: object,
    *,
    candidate_index: int = 1,
    paths: object | None = None,
) -> str:
    """The CLI-equivalent YAML for one candidate, including its header comments."""
    try:
        if isinstance(paths, (list, tuple)):
            report = {"candidates": [candidate], "paths": list(paths)}
            return candidate_config.render_config(report, candidate_index=candidate_index)
        return candidate_config.render_config(candidate, candidate_index=candidate_index)
    except InspectionError as exc:
        raise ConfigValidationError(str(exc)) from exc


# -- workspace ---------------------------------------------------------------


def _iso(moment: object) -> str | None:
    if moment is None:
        return None
    isoformat = getattr(moment, "isoformat", None)
    return isoformat(timespec="seconds") if callable(isoformat) else None


def _document_stem(path: Path) -> str:
    name = path.name
    lowered = name.lower()
    for suffix in (".xml.gz", ".xml"):
        if lowered.endswith(suffix):
            return name[: -len(suffix)] or name
    return path.stem


class Workspace:
    """The state directory, the stores in it, and the rules for opening and running."""

    def __init__(self, state_dir: Path | str | None = None) -> None:
        self.state_dir = Path(state_dir) if state_dir is not None else default_state_dir()
        self.recent = RecentFiles(self.state_dir / RECENT_FILES_NAME)
        self.configs = ConfigLibrary(self.state_dir)
        self.settings = SettingsStore(self.state_dir / SETTINGS_FILE_NAME)
        self.history = JobHistory(self.state_dir / HISTORY_FILE_NAME)

    # -- documents ---------------------------------------------------------

    def validate_document(self, raw: object) -> Path:
        """The path of a document the workbench is willing to open, or an ``ApiError``."""
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(400, "a document path is required")
        text = raw.strip().strip('"').strip("'")
        path = Path(text).expanduser()
        with contextlib.suppress(OSError):
            path = path.resolve()
        if not path.exists():
            raise ApiError(400, f"file not found: {path}")
        if path.is_dir():
            raise ApiError(400, f"not a file: {path}")
        if not looks_like_document(path):
            raise ApiError(400, "only .xml and .xml.gz files can be opened")
        return path

    def describe_document(self, path: Path) -> dict[str, object]:
        info = describe(path)
        return {
            "path": str(info.path),
            "name": info.path.name,
            "size_bytes": info.size_bytes,
            "size_mib": round(info.size_mib, 4),
            "modified": _iso(info.modified),
            "exists": info.exists,
            "estimated_seconds": round(info.estimated_seconds(), 2),
            "estimate_note": info.estimate_note(),
        }

    def open_document(self, raw: object) -> dict[str, object]:
        """Validate a document, remember it, and describe it."""
        path = self.validate_document(raw)
        self.recent.add(path)
        return self.describe_document(path)

    def recent_entries(self) -> list[dict[str, object]]:
        entries: list[dict[str, object]] = []
        for entry in self.recent.entries():
            info = describe(entry.path)
            entries.append(
                {
                    "path": str(entry.path),
                    "name": entry.path.name,
                    "exists": entry.exists,
                    "size_bytes": info.size_bytes,
                    "size_mib": round(info.size_mib, 4),
                    "modified": _iso(info.modified),
                }
            )
        return entries

    def remove_recent(self, raw: object) -> None:
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(400, "a path is required")
        self.recent.remove(Path(raw.strip()))

    # -- output paths ------------------------------------------------------

    def validate_out_dir(self, raw: object) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(400, "an output directory is required")
        path = Path(raw.strip().strip('"').strip("'")).expanduser()
        with contextlib.suppress(OSError):
            path = path.resolve()
        if path.exists() and not path.is_dir():
            raise ApiError(400, f"not a directory: {path}")
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ApiError(400, f"cannot create the output directory {path}: {exc}") from exc
        return path

    def output_name(
        self,
        raw: object,
        source: Path,
        output_format: str,
        *,
        checkpointing: bool,
    ) -> str:
        """The output file (or parts directory) name inside the output directory."""
        default = (
            _document_stem(source) if checkpointing else f"{_document_stem(source)}.{output_format}"
        )
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return default
        if not isinstance(raw, str):
            raise ApiError(400, "output_name must be a string")
        name = raw.strip()
        if (
            any(separator in name for separator in ("/", "\\"))
            or name in {".", ".."}
            or any(ord(character) < 32 for character in name)
        ):
            raise ApiError(400, "output_name must be a plain file name, not a path")
        if checkpointing:
            return name
        if not name.lower().endswith(f".{output_format}"):
            name = f"{name}.{output_format}"
        if name.rstrip(" .").casefold() in _RESERVED_OUTPUT_NAMES:
            raise ApiError(
                400,
                f"output_name {name!r} conflicts with the run's own "
                f"{name.rstrip(' .')!r}; choose a different output name",
            )
        return name

    # -- configs -----------------------------------------------------------

    def validate_config(self, payload: object) -> dict[str, object]:
        """Normalize a config mapping, turning a ``ConfigValidationError`` into a 400."""
        try:
            return normalize_config(payload)
        except ConfigValidationError as exc:
            raise ApiError(400, str(exc)) from exc

    def save_config(self, name: object, config: object) -> dict[str, object]:
        if not isinstance(name, str) or not ConfigLibrary.is_usable_name(name):
            raise ApiError(400, "that config name cannot be used as a file name")
        normalized = self.validate_config(config)
        text = render_config_yaml(normalized)
        saved = self.configs.save(name.strip(), text)
        return {
            "name": saved.name,
            "path": str(saved.path),
            "yaml": text,
            "config": normalized,
        }

    def load_config(self, name: object) -> dict[str, object]:
        if not isinstance(name, str) or not ConfigLibrary.is_usable_name(name):
            raise ApiError(400, "that config name cannot be used as a file name")
        saved = self.configs.load(name.strip())
        if not saved.path.is_file():
            raise ApiError(404, f"no saved config named {name!r}")
        try:
            text = saved.read()
        except UnicodeError as exc:
            return {
                "name": saved.name,
                "path": str(saved.path),
                "text": "",
                "yaml": "",
                "config": None,
                "error": f"{saved.path} is not valid UTF-8: {exc}",
            }
        except OSError as exc:
            raise ApiError(404, f"could not read {saved.path}: {exc}") from exc
        self.configs.note_opened(saved.path)
        try:
            config: dict[str, object] | None = parse_config_text(text)
            error: str | None = None
        except ConfigValidationError as exc:
            config = None
            error = str(exc)
        return {
            "name": saved.name,
            "path": str(saved.path),
            "text": text,
            "yaml": text,
            "config": config,
            "error": error,
        }

    def delete_config(self, name: object) -> dict[str, object]:
        if not isinstance(name, str) or not ConfigLibrary.is_usable_name(name):
            raise ApiError(400, "that config name cannot be used as a file name")
        self.configs.remove(name.strip())
        return {"ok": True}

    def list_configs(self) -> list[dict[str, object]]:
        listed: list[dict[str, object]] = []
        for name in self.configs.names():
            saved = self.configs.load(name)
            record: str | None = None
            field_count: int | None = None
            error: str | None = None
            try:
                parsed = parse_config_text(saved.read())
            except (OSError, UnicodeError, ConfigValidationError) as exc:
                error = str(exc)
            else:
                record = str(parsed.get("record", ""))
                fields = parsed.get("fields")
                field_count = len(fields) if isinstance(fields, Mapping) else None
            listed.append(
                {
                    "name": name,
                    "record": record,
                    "fields": field_count,
                    "error": error,
                }
            )
        return listed

    # -- settings ----------------------------------------------------------

    def get_settings(self) -> dict[str, object]:
        return self.settings.read().as_dict()

    def update_settings(self, changes: object) -> dict[str, object]:
        if not isinstance(changes, Mapping):
            raise ApiError(400, "settings must be a mapping")
        unknown = sorted(set(changes) - set(DEFAULTS))
        if unknown:
            raise ApiError(400, f"unknown setting(s): {', '.join(unknown)}")
        validated: dict[str, object] = {}
        for key, value in changes.items():
            if key == "batch_size":
                if type(value) is not int or not 1 <= value <= _MAX_BATCH_SIZE:
                    raise ApiError(
                        400, f"batch_size must be an integer from 1 to {_MAX_BATCH_SIZE}"
                    )
                validated[key] = value
            elif key == "format":
                if value not in FORMATS:
                    raise ApiError(400, f"format must be one of {', '.join(FORMATS)}")
                validated[key] = value
            elif key == "language":
                if value not in LANGUAGES:
                    raise ApiError(400, f"language must be one of {', '.join(LANGUAGES)}")
                validated[key] = value
            elif key == "on_error":
                if value not in ON_ERROR:
                    raise ApiError(400, f"on_error must be one of {', '.join(ON_ERROR)}")
                validated[key] = value
            elif key == "theme":
                if value not in THEMES:
                    raise ApiError(400, f"theme must be one of {', '.join(THEMES)}")
                validated[key] = value
        updated = self.settings.set(**validated)
        return updated.as_dict()

    # -- history -----------------------------------------------------------

    @staticmethod
    def _rows_total(entry: HistoryEntry) -> int | None:
        """Rows a checkpointed run wrote in total, from its own report.

        The report's top-level ``rows`` is the last part's writer count, while
        ``checkpoint.rows_this_run`` is the cumulative number. Reading the block the CLI
        wrote is not a second opinion -- it is the same report, read for the field that
        answers the question the history row asks.
        """
        if entry.checkpoint_directory is None or not entry.report_path.is_file():
            return entry.rows
        try:
            payload = json.loads(entry.report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return entry.rows
        block = payload.get("checkpoint") if isinstance(payload, dict) else None
        if isinstance(block, dict):
            parts = block.get("parts")
            if isinstance(parts, list):
                sizes = [part.get("rows") for part in parts if isinstance(part, dict)]
                if sizes and all(
                    isinstance(size, int) and not isinstance(size, bool) for size in sizes
                ):
                    return sum(sizes)
            rows = block.get("rows_this_run")
            if isinstance(rows, int) and not isinstance(rows, bool):
                return rows
        return entry.rows

    def _history_entry(self, entry: HistoryEntry) -> dict[str, object]:
        config_path = self.history.config_for(entry.directory)
        return {
            "directory": str(entry.directory),
            "report_path": str(entry.report_path),
            "source": None if entry.source is None else str(entry.source),
            "output": None if entry.output is None else str(entry.output),
            "started_at": _iso(entry.started_at),
            "finished_at": _iso(entry.finished_at),
            "elapsed_seconds": entry.elapsed_seconds,
            "peak_rss_mb": entry.peak_rss_mb,
            "rows": entry.rows,
            "rows_total": self._rows_total(entry),
            "rejected": entry.rejected,
            "config_hash": entry.config_hash,
            "record_path": entry.record_path,
            "output_format": entry.output_format,
            "status": entry.status,
            "error_type": entry.error_type,
            "checkpoint_directory": (
                None if entry.checkpoint_directory is None else str(entry.checkpoint_directory)
            ),
            "checkpoint_every": entry.checkpoint_every,
            "records_consumed": entry.records_consumed,
            "complete": entry.complete,
            "complete_source": entry.complete_source,
            "readable": entry.readable,
            "unreadable_reason": entry.unreadable_reason,
            "has_report": entry.has_report,
            "is_ok": entry.is_ok,
            "is_known": entry.is_known,
            "can_resume": entry.can_resume,
            "config_path": None if config_path is None else str(config_path),
            "config_exists": bool(config_path is not None and config_path.is_file()),
        }

    def history_entries(self) -> list[dict[str, object]]:
        return [self._history_entry(entry) for entry in self.history.entries()]

    def note_history(
        self,
        output: Path | str,
        *,
        checkpointing: bool,
        config: Path | str | None = None,
    ) -> None:
        self.history.note(output, checkpointing=checkpointing, config=config)

    def _remembered_directory(self, raw: object) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(400, "a history directory is required")
        target = Path(raw.strip())
        remembered = self.history.directories()
        if target in remembered:
            return target
        with contextlib.suppress(OSError):
            resolved = target.resolve()
        for directory in remembered:
            try:
                if directory.resolve() == resolved:
                    return directory
            except OSError:
                continue
        raise ApiError(404, "that directory is not in the run history")

    def history_report(self, raw_directory: object) -> dict[str, object]:
        directory = self._remembered_directory(raw_directory)
        report_path = directory / RUN_REPORT_NAME
        if not report_path.is_file():
            raise ApiError(404, "there is no run report in that directory")
        try:
            text = report_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ApiError(404, f"could not read {report_path}: {exc}") from exc
        try:
            report: dict[str, Any] | None = json.loads(text)
            error: str | None = None
        except json.JSONDecodeError as exc:
            report = None
            error = f"the report is not valid JSON: {exc}"
        if report is not None and not isinstance(report, dict):
            report = None
            error = "the report is not a JSON object"
        return {
            "directory": str(directory),
            "report_path": str(report_path),
            "text": text,
            "report": report,
            "error": error,
        }

    def forget_history(self, raw_directory: object) -> dict[str, object]:
        directory = self._remembered_directory(raw_directory)
        self.history.forget(directory)
        return {"ok": True}

    # -- snapshot ----------------------------------------------------------

    def state(self) -> dict[str, object]:
        return {
            "version": __version__,
            "settings_saved": (self.state_dir / SETTINGS_FILE_NAME).is_file(),
            "settings": self.get_settings(),
            "recent": self.recent_entries(),
            "configs": self.list_configs(),
            "history": self.history_entries(),
        }
