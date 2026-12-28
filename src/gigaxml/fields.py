"""Field extraction from one record element.

This module is deliberately built around a single constraint: **a record element
is only valid inside the loop body it was yielded in.** The reader clears and
unlinks the record as soon as the consumer asks for the next one, so nothing here
may keep an ``Element`` past the call it was handed to. That is why
:func:`extract_record` returns a dict of scalars rather than a tree of elements,
and why the only element references held anywhere in this file are the ones inside
:func:`_matches_for`'s memo, which is created and dropped within a single
``extract_record`` call.

**Field paths are relative to the record element** and Phase 2 implements only
five forms:

===============  ==========================================
``@id``          an attribute of the record element itself
``.``            the record element's own text
``Name``         the text of a child element
``Manufacturer/Name``  step down through children, then text
``Price/@currency``    step down, then read an attribute
===============  ==========================================

Absolute paths (``/`` or ``//``) belong to the *record* path and are rejected
here. So are ``..``, predicates, wildcards and functions -- Phase 2 is not a
partial XPath implementation, and silently ignoring a construct a user wrote
would be worse than refusing it.

**Text is normalised the same way everywhere:**

    ``"".join(elem.itertext())`` -> collapse whitespace runs -> strip

``itertext()`` includes the indentation of every nested element, so a price
element written as ``<price>\n  49.90\n</price>`` would otherwise coerce with
leading and trailing whitespace. The rule is defined once here and pinned by tests.

**Cost.** Descent uses C-level ``findall``, memoized per ``(node, tag)`` for the
duration of one :func:`extract_record` call, so a config reading several fields out
of the same wrapper does not rescan the record's children once per field.

The parser-free half of this module -- :class:`FieldType`, :class:`FieldConfig`,
:class:`FieldPathSpec`, :class:`ExtractionResult`, :func:`parse_field_path` and
:func:`coerce_value` -- lives in :mod:`gigaxml.field_shape` and is re-exported
here so existing imports keep working. This module keeps the ``lxml`` dependency
because :func:`normalize_text` and :func:`extract_record` read elements.
"""

from __future__ import annotations

from collections.abc import Sequence

from lxml import etree

from gigaxml.errors import MissingRequiredFieldError
from gigaxml.field_shape import (
    ExtractionResult,
    FieldConfig,
    FieldPathSpec,
    FieldType,
    coerce_value,
    parse_field_path,
)

__all__ = [
    "ExtractionResult",
    "FieldConfig",
    "FieldPathSpec",
    "FieldType",
    "coerce_value",
    "extract_record",
    "normalize_text",
    "parse_field_path",
]


def normalize_text(elem: etree._Element) -> str:
    """Whitespace-normalised text of ``elem`` and all of its descendants.

    ``"".join(elem.itertext())`` -> collapse every whitespace run to one space ->
    strip. ``str.split()`` already splits on arbitrary whitespace runs and drops
    leading and trailing ones, so the collapse and the strip are the same step.

    Nested markup is flattened into the text: ``<a>x<b>y</b>z</a>`` normalises to
    ``"xyz"``. Element boundaries are not turned into spaces, because that would
    invent whitespace that is not in the document.

    A leaf element (no children) reads ``elem.text`` directly: that is the same
    rule, and it avoids building an iterator for the common case.
    """
    if len(elem) == 0:
        text = elem.text
        return " ".join(text.split()) if text else ""
    return " ".join("".join(elem.itertext()).split())


def extract_record(
    record: etree._Element,
    fields: Sequence[FieldConfig],
) -> ExtractionResult:
    """Extract every configured field from one record element.

    The record and everything under it are read **during this call** and reduced
    to plain Python values; no element reference survives it. See the module
    docstring for why that matters.

    **Cost.** Descent asks the tree for the children matching one tag per path
    step. ``findall`` is C-level and cheap (measured ~3.4 ns per child scanned),
    so the thing worth avoiding is scanning the *same* tag twice: a config that
    reads ``manufacturer/name`` and ``manufacturer/country`` used to walk the
    record's children once per field. Matches are therefore memoized per
    ``(node, tag)`` for the duration of this call, which drops the repeated
    factor without giving up C-level scanning.

    Args:
        record: the element yielded by :class:`~gigaxml.parser.streaming.StreamingRecordReader`.
        fields: the validated field definitions, normally ``config.fields``.

    Returns:
        The extracted values plus per-field multi-match counts.

    Raises:
        MissingRequiredFieldError: a ``required`` field was absent.
        FieldTypeError: a present field's text did not convert.
    """
    values: dict[str, object] = {}
    multi_matches: dict[str, int] = {}
    # Shared for the whole call. See `_matches_for` for why this is keyed by
    # (node, tag) rather than holding a per-node bucket of all children.
    cache: dict[tuple[etree._Element, str], list[etree._Element]] = {}

    for field in fields:
        node, discarded = _descend(record, field.spec, cache)
        if discarded:
            multi_matches[field.name] = discarded

        if node is None:
            _record_missing(field, values)
            continue

        if field.spec.attribute is not None:
            raw = node.get(field.spec.attribute)
            if raw is None:
                _record_missing(field, values)
                continue
            text = " ".join(raw.split())
        else:
            text = normalize_text(node)

        values[field.name] = coerce_value(text, field.type, field.name)

    return ExtractionResult(values=values, multi_matches=multi_matches)


def _matches_for(
    node: etree._Element,
    tag: str,
    cache: dict[tuple[etree._Element, str], list[etree._Element]],
) -> list[etree._Element]:
    """``node.findall(tag)``, memoized per ``(node, tag)`` for one extraction call.

    **Why not bucket every child by tag in one Python pass?** Because that was
    measured and it is slower. On a 5 004-child record, one C-level ``findall``
    costs ~17 us (~3.4 ns per child), while a Python pass building
    ``{tag: [children]}`` costs ~900 us (~180 ns per child) -- about 50x more per
    child. Bucketing only wins past roughly 50 *distinct* tags at a single node,
    which no plausible config reaches, and it made the measured end-to-end case
    6.5x slower. An XPath union (``./a|./b``) was also measured: 172 us against
    120 us for seven separate ``findall`` calls, and lxml's XPath rejects Clark
    notation, so it cannot even express a namespaced tag.

    What *is* worth removing is rescanning the same tag. With the memo, a config
    reading ``manufacturer/name`` and ``manufacturer/country`` scans the record's
    children once for ``manufacturer`` instead of once per field.

    The returned list is the live list from ``findall``: callers must not mutate
    it, and must not keep it beyond this call. Children stay in document order,
    so "first match wins" keeps meaning the same thing.
    """
    key = (node, tag)
    found = cache.get(key)
    if found is None:
        found = node.findall(tag)
        cache[key] = found
    return found


def _descend(
    record: etree._Element,
    spec: FieldPathSpec,
    cache: dict[tuple[etree._Element, str], list[etree._Element]],
) -> tuple[etree._Element | None, int]:
    """Walk ``spec.segments`` down from ``record``.

    Returns:
        ``(element or None, discarded)``. ``discarded`` counts the candidates
        passed over because a step matched more than one child -- the first match
        wins, but the ambiguity is reported rather than hidden.
    """
    node = record
    discarded = 0
    for tag in spec.segments:
        matches = _matches_for(node, tag, cache)
        if not matches:
            return None, discarded
        discarded += len(matches) - 1
        node = matches[0]
    return node, discarded


def _record_missing(field: FieldConfig, values: dict[str, object]) -> None:
    """Store ``None`` for an absent optional field, or fail loudly if required."""
    if field.required:
        raise MissingRequiredFieldError(
            f"required field {field.name!r} is missing from a record (path {field.raw_path!r})",
            field=field.name,
        )
    values[field.name] = None
