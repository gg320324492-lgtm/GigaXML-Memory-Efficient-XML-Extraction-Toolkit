"""The shared, parser-free view of an ``inspect --json`` report.

The CLI's :class:`gigaxml.inspection.models.InspectionReport` is the producer's
model; this module is the consumer's: it parses the JSON contract into a small
dataclass tree that the desktop panels, the web workbench and the tests can read
without importing a parser or Qt. It also owns :func:`paths_to_csv` and the
canonical :meth:`InspectReport.to_dict`, which mirrors the CLI's JSON schema so a
report can round-trip through the web process unchanged.

The parser is deliberately tolerant: a future version may add or move keys, and a
window must degrade rather than crash. A payload missing its top-level shape is
not a report and parses to ``None``.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from gigaxml.inspection.models import FIELD_KINDS, ValueSample, _sampling_dict

__all__ = [
    "Candidate",
    "InspectReport",
    "PathEntry",
    "ValueSample",
    "parse_report",
    "paths_to_csv",
]


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _as_str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _as_str_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _mapping(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if isinstance(key, str)}


@dataclass(frozen=True)
class Candidate:
    """One repeating structure the tool thinks might be the records."""

    path: str
    score: float
    count: int
    shape_consistency: float
    repeat_score: float
    #: The path this candidate sits *inside*, or ``None`` if it is a top-level one.
    #: Read from the JSON rather than inferred from the text, which is the whole point of
    #: the field existing.
    nested_inside: str | None
    depth: int
    child_tags: tuple[str, ...] = ()
    attribute_names: tuple[str, ...] = ()
    namespaces: dict[str, str] = field(default_factory=dict)
    missing_namespaces: tuple[str, ...] = ()
    evidence: str = ""

    @property
    def is_nested(self) -> bool:
        return self.nested_inside is not None

    def to_dict(self) -> dict[str, object]:
        """The candidate fields in the CLI's JSON order (without ``nested_inside``)."""
        return {
            "path": self.path,
            "depth": self.depth,
            "score": round(self.score, 6),
            "count": self.count,
            "repeat_score": round(self.repeat_score, 6),
            "shape_consistency": round(self.shape_consistency, 6),
            "attribute_names": list(self.attribute_names),
            "child_tags": list(self.child_tags),
            "namespaces": dict(self.namespaces),
            "missing_namespaces": list(self.missing_namespaces),
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class PathEntry:
    """One distinct path in the document."""

    path: str
    count: int
    depth: int
    has_children: bool
    shape_consistency: float
    distinct_shapes: int
    dominant_shape_count: int
    child_tags: tuple[str, ...] = ()
    attribute_names: tuple[str, ...] = ()
    shapes_truncated: bool = False

    def to_dict(self) -> dict[str, object]:
        """The path entry in the CLI's JSON order."""
        return {
            "path": self.path,
            "depth": self.depth,
            "count": self.count,
            "attribute_names": list(self.attribute_names),
            "child_tags": list(self.child_tags),
            "has_children": self.has_children,
            "dominant_shape_count": self.dominant_shape_count,
            "distinct_shapes": self.distinct_shapes,
            "shapes_truncated": self.shapes_truncated,
            "shape_consistency": round(self.shape_consistency, 6),
        }


@dataclass(frozen=True)
class InspectReport:
    """Everything ``inspect --json`` said about one document."""

    source: str
    input_mb: float | None
    elements_seen: int
    namespaces: dict[str, str]
    shadowed_prefixes: tuple[str, ...]
    unmapped_namespaces: tuple[str, ...]
    candidates: tuple[Candidate, ...]
    paths: tuple[PathEntry, ...]
    paths_truncated: bool
    paths_limit: int
    paths_tracked: int
    untracked_occurrences: int
    depth_seen: int
    depth_limit: int
    depth_truncated: bool
    values_truncated: bool
    untracked_examples: tuple[str, ...] = ()
    value_samples: dict[str, dict[str, ValueSample]] = field(default_factory=dict)
    value_sampling: dict[str, object] = field(default_factory=dict)
    preliminary: bool = False
    complete: bool = True
    sampled_bytes: int | None = None
    sampled_records: int | None = None
    value_sampling_enabled: bool = False

    @property
    def has_warnings(self) -> bool:
        """Whether anything about this report deserves to be shown prominently.

        Kept together so a panel cannot accidentally show one warning and forget another:
        each of these means the picture is incomplete or ambiguous, and a user reading the
        candidate list without knowing that would draw the wrong conclusion.
        """
        return bool(
            self.shadowed_prefixes
            or self.unmapped_namespaces
            or self.paths_truncated
            or self.depth_truncated
            or self.values_truncated
            or self.preliminary
            or bool(self.value_sampling.get("bounded"))
        )

    def warnings(self) -> list[str]:
        """One line per thing the user should know, in plain language."""
        lines: list[str] = []
        if self.shadowed_prefixes:
            lines.append(
                "These prefixes mean more than one thing in this document, so paths "
                "using them cannot be read as a single namespace: "
                + ", ".join(self.shadowed_prefixes)
            )
        if self.unmapped_namespaces:
            lines.append(
                "These namespaces are used in the document but have no prefix: "
                + ", ".join(self.unmapped_namespaces)
            )
        if self.paths_truncated:
            lines.append(
                f"The path table stopped at {self.paths_limit} distinct paths. "
                f"{self.untracked_occurrences:,} later occurrences were not tracked, so "
                f"the list below is incomplete."
            )
        if self.depth_truncated:
            lines.append(
                f"The document nests deeper than {self.depth_limit} levels and was not "
                f"followed past that."
            )
        if self.values_truncated:
            lines.append(
                "Only a sample of values was collected; the examples shown are not exhaustive."
            )
        if self.preliminary:
            lines.append(
                "This report is preliminary: inspection stopped at the requested sample "
                "boundary, so the counts and candidates are not a census of the document."
            )
        if self.value_sampling.get("bounded"):
            limit = self.value_sampling.get("sample_limit")
            if isinstance(limit, int):
                lines.append(
                    f"Types were inferred from the first {limit:,} sampled record(s); "
                    "adjust them by hand if the tail differs."
                )
            else:
                lines.append(
                    "Types were inferred from a bounded sample; adjust them by hand if "
                    "the tail differs."
                )
        return lines

    def candidate_for(self, path: str) -> Candidate | None:
        for candidate in self.candidates:
            if candidate.path == path:
                return candidate
        return None

    def to_dict(self) -> dict[str, object]:
        """The CLI's JSON schema, so a parsed report round-trips byte-for-byte."""
        result: dict[str, object] = {
            "field_kinds": dict(FIELD_KINDS),
            "source": self.source,
            "input_mb": self.input_mb,
            "elements_seen": self.elements_seen,
        }
        if self.preliminary or self.sampled_bytes is not None or self.sampled_records is not None:
            result["preliminary"] = self.preliminary
            result["complete"] = self.complete
            if self.sampled_bytes is not None:
                result["sampled_bytes"] = self.sampled_bytes
            if self.sampled_records is not None:
                result["sampled_records"] = self.sampled_records
        result["depth"] = {
            "seen": self.depth_seen,
            "limit": self.depth_limit,
            "truncated": self.depth_truncated,
        }
        result["path_table"] = {
            "tracked": self.paths_tracked,
            "limit": self.paths_limit,
            "truncated": self.paths_truncated,
            "untracked_occurrences": self.untracked_occurrences,
            "untracked_examples": list(self.untracked_examples),
        }
        result["namespaces"] = dict(self.namespaces)
        result["shadowed_prefixes"] = list(self.shadowed_prefixes)
        result["unmapped_namespaces"] = list(self.unmapped_namespaces)
        result["value_sampling"] = _sampling_dict(self.values_truncated, self.value_sampling)
        if self.value_sampling_enabled or self.value_samples:
            result["value_samples"] = {
                path: {
                    slot: {
                        "values": list(sample.values),
                        "observed": sample.observed,
                        "truncated": sample.truncated,
                    }
                    for slot, sample in by_slot.items()
                }
                for path, by_slot in self.value_samples.items()
            }
        result["candidates"] = [
            {**candidate.to_dict(), "nested_inside": candidate.nested_inside}
            for candidate in self.candidates
        ]
        result["paths"] = [entry.to_dict() for entry in self.paths]
        return result


def parse_report(payload: object) -> InspectReport | None:
    """Turn a decoded ``--json`` payload into a report, or ``None`` if it is not one.

    ``None`` rather than an exception, for the same reason the progress parser returns
    ``None``: the child may print something unexpected, and a window must not fall over
    because of it. A payload missing its top-level shape is not a report.
    """
    data = _mapping(payload)
    if not data or "candidates" not in data:
        return None

    depth = _mapping(data.get("depth"))
    table = _mapping(data.get("path_table"))
    sampling = _mapping(data.get("value_sampling"))

    return InspectReport(
        source=_as_str(data.get("source")),
        input_mb=_as_float(data.get("input_mb")),
        elements_seen=_as_int(data.get("elements_seen")) or 0,
        namespaces={
            key: value
            for key, value in _mapping(data.get("namespaces")).items()
            if isinstance(value, str)
        },
        shadowed_prefixes=_as_str_tuple(data.get("shadowed_prefixes")),
        unmapped_namespaces=_as_str_tuple(data.get("unmapped_namespaces")),
        candidates=tuple(_candidate(item) for item in _list(data.get("candidates"))),
        paths=tuple(_path_entry(item) for item in _list(data.get("paths"))),
        paths_truncated=bool(table.get("truncated")),
        paths_limit=_as_int(table.get("limit")) or 0,
        paths_tracked=_as_int(table.get("tracked")) or 0,
        untracked_occurrences=_as_int(table.get("untracked_occurrences")) or 0,
        depth_seen=_as_int(depth.get("seen")) or 0,
        depth_limit=_as_int(depth.get("limit")) or 0,
        depth_truncated=bool(depth.get("truncated")),
        values_truncated=bool(sampling.get("truncated")),
        untracked_examples=_as_str_tuple(table.get("untracked_examples")),
        value_samples=_value_samples(data.get("value_samples")),
        value_sampling=dict(sampling),
        preliminary=bool(data.get("preliminary")),
        complete=data.get("complete") is not False,
        sampled_bytes=_as_int(data.get("sampled_bytes")),
        sampled_records=_as_int(data.get("sampled_records")),
        value_sampling_enabled="value_samples" in data,
    )


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _candidate(item: object) -> Candidate:
    data = _mapping(item)
    nested = data.get("nested_inside")
    return Candidate(
        path=_as_str(data.get("path")),
        score=_as_float(data.get("score")) or 0.0,
        count=_as_int(data.get("count")) or 0,
        shape_consistency=_as_float(data.get("shape_consistency")) or 0.0,
        repeat_score=_as_float(data.get("repeat_score")) or 0.0,
        nested_inside=nested if isinstance(nested, str) else None,
        depth=_as_int(data.get("depth")) or 0,
        child_tags=_as_str_tuple(data.get("child_tags")),
        attribute_names=_as_str_tuple(data.get("attribute_names")),
        namespaces={
            key: value
            for key, value in _mapping(data.get("namespaces")).items()
            if isinstance(value, str)
        },
        missing_namespaces=_as_str_tuple(data.get("missing_namespaces")),
        evidence=_as_str(data.get("evidence")),
    )


def _path_entry(item: object) -> PathEntry:
    data = _mapping(item)
    return PathEntry(
        path=_as_str(data.get("path")),
        count=_as_int(data.get("count")) or 0,
        depth=_as_int(data.get("depth")) or 0,
        has_children=bool(data.get("has_children")),
        shape_consistency=_as_float(data.get("shape_consistency")) or 0.0,
        distinct_shapes=_as_int(data.get("distinct_shapes")) or 0,
        dominant_shape_count=_as_int(data.get("dominant_shape_count")) or 0,
        child_tags=_as_str_tuple(data.get("child_tags")),
        attribute_names=_as_str_tuple(data.get("attribute_names")),
        shapes_truncated=bool(data.get("shapes_truncated")),
    )


def _value_samples(raw: object) -> dict[str, dict[str, ValueSample]]:
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, dict[str, ValueSample]] = {}
    for path, by_slot in raw.items():
        if not isinstance(path, str) or not isinstance(by_slot, Mapping):
            continue
        slots: dict[str, ValueSample] = {}
        for slot, sample in by_slot.items():
            if not isinstance(slot, str):
                continue
            if isinstance(sample, ValueSample):
                slots[slot] = sample
                continue
            data = _mapping(sample)
            values = data.get("values")
            if not isinstance(values, list):
                values = sample if isinstance(sample, list) else []
            slots[slot] = ValueSample(
                values=tuple(str(value) for value in values),
                observed=_as_int(data.get("observed")) or len(values),
                truncated=bool(data.get("truncated")),
            )
        result[path] = slots
    return result


def paths_to_csv(report: InspectReport) -> str:
    """The path table as CSV, for the export the brief asks for.

    Written here rather than in the panel so the escaping is testable: a path containing a
    comma or a quote is entirely possible in XML, and a naive join would produce a file
    that a spreadsheet reads as the wrong number of columns.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["path", "count", "depth", "has_children", "shape_consistency", "distinct_shapes"]
    )
    for entry in report.paths:
        writer.writerow(
            [
                entry.path,
                entry.count,
                entry.depth,
                entry.has_children,
                entry.shape_consistency,
                entry.distinct_shapes,
            ]
        )
    return buffer.getvalue()
