"""Render a record candidate as a YAML config without importing a parser.

This is the pure half of ``inspect --generate-config``: it takes a report (either
:class:`gigaxml.inspection.models.InspectionReport` or the desktop's JSON-parsed
report), a 1-based candidate index and optional value samples, and returns the YAML
text. It imports no lxml, no parser, no field layer and no config loader, so the
desktop panels can build a config without starting an ``inspect`` child.

The output is byte-for-byte what
:func:`gigaxml.inspection.config_generator.generate_config` writes;
``tests/unit/test_candidate_config.py`` compares the two directly. The CLI and web
workbench can adopt this function in WS4 without changing their output.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Mapping, Sequence

import yaml

from gigaxml.errors import InspectionError

__all__ = [
    "field_name",
    "infer_type_from_values",
    "render_config",
    "unique_field_name",
]

_INTEGER_LITERAL = re.compile(r"^[+-]?\d+$")
_NUMERIC_LITERAL = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
_BOOL_TRUE = frozenset({"true", "1", "yes"})
_BOOL_FALSE = frozenset({"false", "0", "no"})


def field_name(slot: str) -> str:
    """Turn a path slot into a usable field name (``@currency`` -> ``currency``)."""
    name = slot.removeprefix("@")
    _, _, local = name.partition(":")
    return local or name


def unique_field_name(slot: str, taken: set[str]) -> str:
    """A field name that does not collide with one already chosen."""
    base = field_name(slot)
    name = base
    suffix = 2
    while name in taken:
        name = f"{base}_{suffix}"
        suffix += 1
    taken.add(name)
    return name


def _converts(value: str, type_name: str) -> bool:
    if type_name == "int":
        if not _INTEGER_LITERAL.match(value):
            return False
        try:
            int(value)
        except ValueError:
            return False
        return True
    if type_name == "float":
        if not _NUMERIC_LITERAL.match(value):
            return False
        try:
            float(value)
        except ValueError:
            return False
        return True
    if type_name == "bool":
        lowered = value.lower()
        return lowered in _BOOL_TRUE or lowered in _BOOL_FALSE
    if type_name == "date":
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    return True


def infer_type_from_values(values: Sequence[str]) -> tuple[str, str]:
    """Infer the narrowest safe type for a field from observed values.

    Returns ``(type_name, evidence)`` and never returns ``decimal``. The rules and
    evidence wording match :func:`gigaxml.inspection.inference.infer_field_type`.
    """
    if not values:
        return "string", "no values sampled"
    shown = ", ".join(repr(value) for value in values[:8])
    if len(values) > 8:
        shown += ", ..."
    sample = f"{len(values)} distinct value(s): {shown}"
    for type_name, why in (
        ("int", "every sampled value is a whole number"),
        ("float", "every sampled value is numeric but not integral"),
        ("bool", "every sampled value is a boolean spelling"),
        ("date", "every sampled value parses as an ISO date"),
    ):
        if all(_converts(value, type_name) for value in values):
            return type_name, f"{why}; {sample}"
    return "string", f"values do not share a narrower type; {sample}"


def _nested_inside(report: object, candidate: object) -> str | None:
    if hasattr(candidate, "nested_inside"):
        nested = candidate.nested_inside
        return nested if isinstance(nested, str) else None
    method = getattr(report, "nested_inside", None)
    if callable(method):
        nested = method(candidate)
        return nested if isinstance(nested, str) else None
    candidate_path = getattr(candidate, "path", "")
    for other in getattr(report, "candidates", ()):
        other_path = getattr(other, "path", "")
        if other is not candidate and candidate_path.startswith(f"{other_path}/"):
            return other_path
    return None


def _index_of(candidates: Sequence[object], path: str | None) -> int:
    if path is None:
        return 0
    return next(
        (
            index
            for index, candidate in enumerate(candidates, start=1)
            if getattr(candidate, "path", None) == path
        ),
        0,
    )


def _sample_values(sample: object) -> tuple[str, ...]:
    if sample is None:
        return ()
    values = getattr(sample, "values", None)
    if values is None and isinstance(sample, Mapping):
        values = sample.get("values")
    if values is None:
        values = sample
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        return ()
    return tuple(str(value) for value in values)


def render_config(
    report: object,
    *,
    candidate_index: int = 1,
    infer_types: bool = False,
    value_samples: Mapping[str, Mapping[str, object]] | None = None,
    values_truncated: bool | None = None,
) -> str:
    """Render a runnable YAML config for one candidate.

    Args:
        report: an inspection report or the desktop's parsed report.
        candidate_index: 1-based index into ``report.candidates``.
        infer_types: sample-based type inference; off by default.
        value_samples: optional ``{path: {slot: values}}`` override, used when the
            report itself carries no samples (the desktop report).
        values_truncated: optional override for the report's truncation flag.

    Returns:
        YAML text that :func:`gigaxml.config.load_config` accepts.

    Raises:
        InspectionError: no candidates, index out of range, or a candidate whose
            path uses a prefix bound to more than one URI.
    """
    candidates = tuple(getattr(report, "candidates", ()))
    source = getattr(report, "source", "")
    if not candidates:
        raise InspectionError(
            f"no record candidate was found in {source!r}: no path repeats at "
            f"least twice with a child or an attribute; inspect the path table and "
            f"write the record path by hand"
        )
    if not 1 <= candidate_index <= len(candidates):
        raise InspectionError(
            f"candidate {candidate_index} does not exist; {source!r} has "
            f"{len(candidates)} candidate(s)"
        )

    candidate = candidates[candidate_index - 1]
    candidate_path = getattr(candidate, "path", "")
    missing = tuple(getattr(candidate, "missing_namespaces", ()))
    if missing:
        raise InspectionError(
            f"candidate {candidate_path!r} uses namespace prefix(es) {list(missing)} that are "
            f"bound to more than one URI along its own path; a single config cannot "
            f"express that, so the record path has to be chosen by hand"
        )

    container = _nested_inside(report, candidate)
    container_index = _index_of(candidates, container)

    fields: dict[str, dict[str, object]] = {}
    taken: set[str] = set()
    attribute_names = tuple(getattr(candidate, "attribute_names", ()))
    child_tags = tuple(getattr(candidate, "child_tags", ()))
    for slot in (*attribute_names, *child_tags):
        fields[unique_field_name(str(slot), taken)] = {"path": slot}

    evidence: list[str] = []
    if infer_types:
        if value_samples is None:
            raw_samples = getattr(report, "value_samples", {})
            by_slot = (
                raw_samples.get(candidate_path, {}) if isinstance(raw_samples, Mapping) else {}
            )
        else:
            by_slot = value_samples.get(candidate_path, {})
        if not isinstance(by_slot, Mapping):
            by_slot = {}
        for name, definition in fields.items():
            sample = by_slot.get(str(definition["path"]))
            if sample is None:
                evidence.append(f"#   {name}: no values sampled, left as string")
                continue
            field_type, why = infer_type_from_values(_sample_values(sample))
            definition["type"] = field_type
            evidence.append(f"#   {name}: {field_type} -- {why}")
        report_truncated = bool(getattr(report, "values_truncated", False))
        truncated = report_truncated if values_truncated is None else bool(values_truncated)
        if truncated:
            evidence.append("#   value sampling was truncated; some fields may be under-sampled")

    header = [
        "# Generated by `gigaxml inspect` -- a STARTING POINT, not a conclusion.",
        "#",
        f"# Source: {source}",
        f"# Candidate {candidate_index} of {len(candidates)}: {candidate_path}",
        f"#   {getattr(candidate, 'evidence', '')}",
    ]
    if container is not None:
        header.append(
            f"# WARNING: this candidate is a repeating structure INSIDE candidate "
            f"{container_index} ({container}). It ranks first because it repeats more "
            f"often, which is not always what you want; use `--candidate "
            f"{container_index}` for the record that contains it."
        )
    others = [
        (index, other)
        for index, other in enumerate(candidates, start=1)
        if index != candidate_index and _nested_inside(report, other) is None
    ]
    nested = [
        other
        for other in candidates
        if other is not candidate and _nested_inside(report, other) is not None
    ]
    if others:
        header.append("# Other candidates this document offers, in score order:")
        for index, other in others:
            header.append(
                f"#   {index}. {getattr(other, 'path', '')}  "
                f"(score {getattr(other, 'score', 0.0):.3f}, "
                f"{getattr(other, 'count', 0):,} occurrences)"
            )
    if nested:
        header.append(
            f"# {len(nested)} further repeating path(s) were found *inside* this candidate "
            f"(e.g. {getattr(nested[0], 'path', '')}); run `gigaxml inspect --json` to see them."
        )
    header.append("#")
    header.append("# Field paths are direct children and attributes of the record element.")
    header.append("# Nested fields (a/b) and required flags have to be added by hand.")
    if not infer_types:
        header.append("# Every type is `string`, which is lossless. Re-run with --infer-types to")
        header.append(
            "# narrow int/float/bool/date -- never decimal, which cannot be inferred safely."
        )
    else:
        header.append("# Types below were INFERRED FROM A SAMPLE. Check each one against the")
        header.append("# evidence; a sample can be unrepresentative. `decimal` is never inferred.")
        header.extend(evidence)
        if any(definition.get("type") == "float" for definition in fields.values()):
            header.append(
                "# NOTE: `float` was inferred somewhere. If that field is money, change it to"
            )
            header.append("# `decimal` by hand -- float cannot represent 49.90 exactly.")
    shadowed = tuple(getattr(report, "shadowed_prefixes", ()))
    if shadowed:
        header.append(
            f"# WARNING: prefix(es) {list(shadowed)} are rebound to different "
            f"URIs in this document; check that the mapping below is the one you want."
        )
    header.append("")

    payload: dict[str, object] = {"record": candidate_path}
    namespaces = getattr(candidate, "namespaces", {})
    if namespaces:
        payload["namespaces"] = dict(namespaces)
    payload["fields"] = fields

    body = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False, allow_unicode=True)
    return "\n".join(header) + body
