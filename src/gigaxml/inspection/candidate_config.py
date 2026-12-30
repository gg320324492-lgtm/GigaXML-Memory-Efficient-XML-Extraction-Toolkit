"""Render a record candidate as a YAML config without importing a parser.

This is the pure half of ``inspect --generate-config``: it takes a report (either
:class:`gigaxml.inspection.models.InspectionReport`, the desktop's JSON-parsed
report, or a plain mapping from the web workbench), a 1-based candidate index and
optional value samples, and returns the YAML text. It imports no lxml, no parser,
no field layer and no config loader, so the desktop panels and the web process can
build a config without starting an ``inspect`` child.

The output is byte-for-byte what
:func:`gigaxml.inspection.config_generator.generate_config` writes;
``tests/unit/test_candidate_config.py`` compares the two directly. The CLI, web
workbench and desktop all call :func:`render_config` or
:func:`config_from_candidate`, so there is one rule for field names, ordering,
defaults and error messages.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Mapping, Sequence

import yaml

from gigaxml.errors import InspectionError

__all__ = [
    "candidate_container_fields",
    "config_from_candidate",
    "container_fields",
    "field_name",
    "infer_type_from_values",
    "nested_warning",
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


def _get(obj: object, key: str, default: object = None) -> object:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _str_tuple(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        return ()
    return tuple(str(item) for item in value)


def _candidates(report: object) -> tuple[object, ...]:
    if isinstance(report, Mapping):
        if "candidates" in report:
            raw = report.get("candidates")
            if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
                return ()
            return tuple(raw)
        if "path" in report:
            return (report,)
        return ()
    raw = getattr(report, "candidates", ())
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        return ()
    return tuple(raw)


def _source(report: object) -> str:
    source = _get(report, "source", "")
    return source if isinstance(source, str) else ""


def _nested_inside(report: object, candidate: object) -> str | None:
    nested = _get(candidate, "nested_inside", None)
    if isinstance(nested, str):
        return nested
    method = getattr(report, "nested_inside", None)
    if callable(method):
        nested = method(candidate)
        return nested if isinstance(nested, str) else None
    candidate_path = _get(candidate, "path", "")
    if not isinstance(candidate_path, str):
        return None
    for other in _candidates(report):
        other_path = _get(other, "path", "")
        if (
            other is not candidate
            and isinstance(other_path, str)
            and candidate_path.startswith(f"{other_path}/")
        ):
            return other_path
    return None


def _index_of(candidates: Sequence[object], path: str | None) -> int:
    if path is None:
        return 0
    return next(
        (
            index
            for index, candidate in enumerate(candidates, start=1)
            if _get(candidate, "path", None) == path
        ),
        0,
    )


def _sample_values(sample: object) -> tuple[str, ...]:
    if sample is None:
        return ()
    values = _get(sample, "values", None)
    if values is None and isinstance(sample, Mapping):
        values = sample.get("values")
    if values is None:
        values = sample
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        return ()
    return tuple(str(value) for value in values)


def _slot_sequence(candidate: object, key: str) -> tuple[object, ...]:
    value = _get(candidate, key, ())
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise InspectionError("candidate attribute_names and child_tags must be lists")
    return tuple(value)


def _candidate_fields(candidate: object) -> dict[str, dict[str, object]]:
    fields: dict[str, dict[str, object]] = {}
    taken: set[str] = set()
    slots = (
        *_slot_sequence(candidate, "attribute_names"),
        *_slot_sequence(candidate, "child_tags"),
    )
    for slot in slots:
        if not isinstance(slot, str) or not slot.strip():
            continue
        fields[unique_field_name(slot, taken)] = {"path": slot}
    return fields


def _missing_namespaces(candidate: object) -> tuple[str, ...]:
    missing = _get(candidate, "missing_namespaces", ())
    if isinstance(missing, (str, bytes)) or not isinstance(missing, Sequence):
        return ()
    return tuple(str(item) for item in missing)


def _evidence(candidate: object) -> str:
    evidence = _get(candidate, "evidence", None)
    if isinstance(evidence, str) and evidence:
        return evidence
    if isinstance(candidate, Mapping) and any(
        key in candidate for key in ("count", "shape_consistency", "repeat_score")
    ):
        count = _get(candidate, "count", 0)
        shape = _get(candidate, "shape_consistency", 0.0)
        repeat = _get(candidate, "repeat_score", 0.0)
        if (
            isinstance(count, int)
            and isinstance(shape, (int, float))
            and isinstance(repeat, (int, float))
        ):
            return (
                f"{count:,} occurrences; sibling structure consistency "
                f"{shape:.1%}; repeat term {repeat:.3f} "
                f"(relative to the most frequent path in this document)"
            )
    return ""


def _value_samples_for(
    report: object,
    candidate: object,
    candidate_path: str,
    override: Mapping[str, Mapping[str, object]] | None,
) -> Mapping[str, object]:
    if override is not None:
        raw: object = override
    else:
        raw = _get(report, "value_samples", None)
        if raw is None:
            raw = _get(candidate, "value_samples", {})
    if not isinstance(raw, Mapping):
        return {}
    by_slot = raw.get(candidate_path, {})
    return by_slot if isinstance(by_slot, Mapping) else {}


def _sampling_for(report: object) -> Mapping[str, object]:
    raw = _get(report, "value_sampling", None)
    return raw if isinstance(raw, Mapping) else {}


def _truncated_for(
    report: object,
    candidate: object,
    override: bool | None,
) -> bool:
    if override is not None:
        return bool(override)
    if isinstance(report, Mapping) and "values_truncated" in report:
        return bool(report.get("values_truncated"))
    if isinstance(report, Mapping) and isinstance(report.get("value_sampling"), Mapping):
        return bool(report["value_sampling"].get("truncated"))
    value = _get(report, "values_truncated", None)
    if value is None:
        value = _get(candidate, "values_truncated", False)
    return bool(value)


def _fields_with_evidence(
    candidate: object,
    *,
    infer_types: bool,
    by_slot: Mapping[str, object],
    truncated: bool,
) -> tuple[dict[str, dict[str, object]], list[str]]:
    fields = _candidate_fields(candidate)
    evidence: list[str] = []
    if infer_types:
        for name, definition in fields.items():
            sample = by_slot.get(str(definition["path"]))
            if sample is None:
                evidence.append(f"#   {name}: no values sampled, left as string")
                continue
            field_type, why = infer_type_from_values(_sample_values(sample))
            definition["type"] = field_type
            evidence.append(f"#   {name}: {field_type} -- {why}")
        if truncated:
            evidence.append("#   value sampling was truncated; some fields may be under-sampled")
    return fields, evidence


def container_fields(
    report: object,
    candidate_path: str,
    fields: Mapping[str, Mapping[str, object]],
) -> list[str]:
    """Names of generated fields whose path is a container element.

    A candidate's direct children are what ``inspect --generate-config`` writes, and
    some of them are containers: ``manufacturer`` with ``name``/``country`` inside,
    ``tags`` with ``tag`` children. Extracting one concatenates every descendant's
    text with no separator (``Kestrel WorksSE``), which looks like data and is not.
    A leaf path such as ``manufacturer/name`` is what the user wants, so the caller
    warns instead of leaving the concatenation silent.

    ``report`` may be a full inspection report (with ``paths``), the desktop's parsed
    report, or a mapping carrying ``paths``; when there is no path table to check
    against the answer is empty rather than a guess.
    """
    raw_paths = _get(report, "paths", ())
    if isinstance(raw_paths, (str, bytes)) or not isinstance(raw_paths, Sequence):
        return []
    prefix = candidate_path.rstrip("/") + "/"
    descendants: list[str] = []
    for entry in raw_paths:
        entry_path = _get(entry, "path", None)
        if isinstance(entry_path, str) and entry_path.startswith(prefix):
            descendants.append(entry_path)
    if not descendants:
        return []
    names: list[str] = []
    for name, definition in fields.items():
        slot = definition.get("path")
        if not isinstance(slot, str) or not slot or slot.startswith("@"):
            continue
        full = f"{candidate_path.rstrip('/')}/{slot}"
        if any(desc.startswith(full + "/") for desc in descendants):
            names.append(name)
    return names


def candidate_container_fields(report: object, candidate: object) -> list[str]:
    """Container fields for a candidate object, without building the whole payload."""
    candidate_path = _get(candidate, "path", "")
    if not isinstance(candidate_path, str) or not candidate_path:
        return []
    return container_fields(report, candidate_path, _candidate_fields(candidate))


def nested_warning(
    candidate_index: int,
    candidate_path: str,
    container_index: int,
    container: str,
) -> str:
    """The CLI's stderr warning for a candidate nested inside another one."""
    return (
        f"warning: candidate {candidate_index} ({candidate_path}) is a repeating "
        f"structure INSIDE candidate {container_index} ({container}). If you meant "
        f"the record that contains it, pass --candidate {container_index}."
    )


def config_from_candidate(
    candidate: object,
    *,
    infer_types: bool = False,
    value_samples: Mapping[str, Mapping[str, object]] | None = None,
    values_truncated: bool | None = None,
    paths: Sequence[object] | None = None,
) -> tuple[dict[str, object], list[str]]:
    """Build the raw config payload for one candidate mapping.

    The web workbench uses this to turn a candidate from an ``inspect --json``
    report into the mapping its fields page edits. The payload has ``record``,
    optional ``namespaces`` and ``fields`` in the same order as
    :func:`render_config`; the caller adds ``version: 1`` and validates it.

    Returns:
        ``(payload, warnings)``. ``warnings`` contains the nested-candidate hint
        and the container-field warning the web UI shows beside the generated config.

    Raises:
        InspectionError: the candidate is not a mapping, has no usable path, has
            malformed slot lists, or uses a prefix bound to more than one URI.
    """
    if not isinstance(candidate, Mapping):
        raise InspectionError("candidate must be a mapping")
    raw_path = candidate.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise InspectionError("candidate path must be a non-empty string")
    path = raw_path.strip()
    missing = _missing_namespaces(candidate)
    if missing:
        raise InspectionError(
            f"candidate {path!r} uses namespace prefix(es) {list(missing)} that are "
            f"bound to more than one URI along its own path; a single config cannot "
            f"express that, so the record path has to be chosen by hand"
        )

    by_slot = _value_samples_for(candidate, candidate, path, value_samples)
    truncated = _truncated_for(candidate, candidate, values_truncated)
    fields, _evidence_lines = _fields_with_evidence(
        candidate,
        infer_types=infer_types,
        by_slot=by_slot,
        truncated=truncated,
    )

    payload: dict[str, object] = {"record": path}
    namespaces = candidate.get("namespaces")
    if isinstance(namespaces, Mapping) and namespaces:
        payload["namespaces"] = {
            str(prefix): str(uri) for prefix, uri in namespaces.items() if isinstance(uri, str)
        }
    payload["fields"] = fields

    warnings: list[str] = []
    nested = candidate.get("nested_inside")
    if isinstance(nested, str) and nested:
        warnings.append(
            f"this candidate is a repeating structure inside {nested}; if you meant the "
            "record that contains it, choose that candidate instead"
        )
    containers = container_fields(
        {"paths": list(paths)} if paths is not None else {},
        path,
        fields,
    )
    if containers:
        warnings.append(
            f"field(s) {', '.join(containers)} point at a container element; extracting "
            "them concatenates descendant text with no separator -- use a leaf path "
            "instead"
        )
    return payload, warnings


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
        report: an inspection report, the desktop's parsed report, or a mapping
            with ``candidates`` (or a single candidate mapping).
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
    candidates = _candidates(report)
    source = _source(report)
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
    candidate_path = _get(candidate, "path", "")
    if not isinstance(candidate_path, str):
        candidate_path = str(candidate_path)
    missing = _missing_namespaces(candidate)
    if missing:
        raise InspectionError(
            f"candidate {candidate_path!r} uses namespace prefix(es) {list(missing)} that are "
            f"bound to more than one URI along its own path; a single config cannot "
            f"express that, so the record path has to be chosen by hand"
        )

    container = _nested_inside(report, candidate)
    container_index = _index_of(candidates, container)

    by_slot = _value_samples_for(report, candidate, candidate_path, value_samples)
    truncated = _truncated_for(report, candidate, values_truncated)
    fields, evidence = _fields_with_evidence(
        candidate,
        infer_types=infer_types,
        by_slot=by_slot,
        truncated=truncated,
    )

    header = [
        "# Generated by `gigaxml inspect` -- a STARTING POINT, not a conclusion.",
        "#",
        f"# Source: {source}",
        f"# Candidate {candidate_index} of {len(candidates)}: {candidate_path}",
        f"#   {_evidence(candidate)}",
    ]
    if container is not None:
        header.append(
            f"# WARNING: this candidate is a repeating structure INSIDE candidate "
            f"{container_index} ({container}). It ranks first because it repeats more "
            f"often, which is not always what you want; use `--candidate "
            f"{container_index}` for the record that contains it."
        )
    if bool(_get(report, "preliminary", False)):
        header.append(
            "# WARNING: this report is PRELIMINARY (inspection stopped at a sample "
            "boundary); candidate counts are not a census of the document."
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
            score = _get(other, "score", 0.0)
            count = _get(other, "count", 0)
            header.append(
                f"#   {index}. {_get(other, 'path', '')}  "
                f"(score {score:.3f}, "
                f"{count:,} occurrences)"
            )
    if nested:
        header.append(
            f"# {len(nested)} further repeating path(s) were found *inside* this candidate "
            f"(e.g. {_get(nested[0], 'path', '')}); run `gigaxml inspect --json` to see them."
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
        sampling = _sampling_for(report)
        bounded = bool(sampling.get("bounded"))
        limit = sampling.get("sample_limit")
        sampled = sampling.get("sampled_records")
        if bounded:
            if isinstance(limit, int) and isinstance(sampled, int):
                header.append(
                    f"# Types are based on the first {sampled:,} sampled record(s) "
                    f"(limit {limit:,} per path); adjust them by hand if the tail differs."
                )
            elif isinstance(limit, int):
                header.append(
                    f"# Types are based on the first {limit:,} sampled record(s) per path; "
                    f"adjust them by hand if the tail differs."
                )
            else:
                header.append(
                    "# Types are based on a bounded sample; adjust them by hand if the "
                    "tail differs."
                )
        elif isinstance(sampled, int):
            header.append(
                f"# Types are based on {sampled:,} sampled record(s) across the document; "
                f"adjust them by hand if the document differs."
            )
        else:
            header.append(
                "# Types are based on sampled values; adjust them by hand if the document differs."
            )
        header.extend(evidence)
        if any(definition.get("type") == "float" for definition in fields.values()):
            header.append(
                "# NOTE: `float` was inferred somewhere. If that field is money, change it to"
            )
            header.append("# `decimal` by hand -- float cannot represent 49.90 exactly.")
    shadowed = _str_tuple(_get(report, "shadowed_prefixes", ()))
    if shadowed:
        header.append(
            f"# WARNING: prefix(es) {list(shadowed)} are rebound to different "
            f"URIs in this document; check that the mapping below is the one you want."
        )
    header.append("")

    payload: dict[str, object] = {"record": candidate_path}
    namespaces = _get(candidate, "namespaces", {})
    if isinstance(namespaces, Mapping) and namespaces:
        payload["namespaces"] = dict(namespaces)
    payload["fields"] = fields

    body = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False, allow_unicode=True)
    return "\n".join(header) + body
