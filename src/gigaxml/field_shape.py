"""Parser-free field definitions, path syntax and value coercion.

This is the half of :mod:`gigaxml.fields` that never touches an XML element: the
:class:`FieldType` enum, the parsed path and field dataclasses, the relative field-path
parser and the value coercer. It imports no ``lxml`` and no parser module, so the
desktop window and the web workbench can validate a config and offer the type list
without loading a parser into the interface process.

:mod:`gigaxml.fields` re-exports every name defined here, so existing imports keep
working; the XML-facing helpers (:func:`~gigaxml.fields.normalize_text` and
:func:`~gigaxml.fields.extract_record`) stay there.
"""

from __future__ import annotations

import datetime
import decimal
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final

from gigaxml.errors import FieldPathError, FieldTypeError
from gigaxml.paths import resolve_attribute_name, resolve_segments

__all__ = [
    "ExtractionResult",
    "FieldConfig",
    "FieldPathSpec",
    "FieldType",
    "coerce_value",
    "parse_field_path",
]

#: A plain integer literal. Underscores are rejected deliberately: ``int("1_000")``
#: is ``1000`` in Python, which would silently accept a value no XML producer
#: meant as a number.
_INTEGER_LITERAL: Final = re.compile(r"^[+-]?\d+$")

#: A plain decimal or scientific literal. Rejects ``nan``/``inf``/hex/underscores:
#: a non-finite number in an extracted field poisons every later aggregate, and
#: the source document has no way to mean one.
_NUMERIC_LITERAL: Final = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")

#: Accepted spellings for a boolean, case-insensitively.
_BOOL_TRUE: Final = frozenset({"true", "1", "yes"})
_BOOL_FALSE: Final = frozenset({"false", "0", "no"})

#: Constructs Phase 2 refuses rather than partially supports.
#:
#: ``*``/``[``/``]``/``(``/``)`` cannot occur in a legal XML name, so a substring
#: scan is safe and gives a much better message than "not a valid XML name".
#: ``..`` is *not* in this list: ``.`` is a legal name character, so ``x..y`` is a
#: valid element name and only a whole ``..`` segment is a parent step.
_UNSUPPORTED_MARKERS: Final = (
    ("*", "a wildcard ('*')"),
    ("[", "a predicate ('[...]')"),
    ("]", "a predicate ('[...]')"),
    ("(", "a function call"),
    (")", "a function call"),
)


class FieldType(Enum):
    """The declared type of a field, and how its text is converted.

    ``decimal`` exists because a price field converted with ``float`` is simply
    wrong: ``0.1 + 0.2`` is not ``0.3``, and money must not accumulate binary
    rounding error. Values of this type are :class:`decimal.Decimal` instances.
    """

    STRING = "string"
    INT = "int"
    FLOAT = "float"
    DECIMAL = "decimal"
    BOOL = "bool"
    DATE = "date"


@dataclass(frozen=True, slots=True)
class FieldPathSpec:
    """A parsed field path, relative to the record element.

    Attributes:
        segments: qualified tags to descend through, outermost first. Empty when
            the path targets the record element itself (``"."``) or only its
            attributes (``"@id"``).
        attribute: the qualified attribute name to read, or ``None`` to read text.
    """

    segments: tuple[str, ...]
    attribute: str | None

    @property
    def targets_self(self) -> bool:
        """``True`` when the path does not descend into any child element."""
        return not self.segments


@dataclass(frozen=True, slots=True)
class FieldConfig:
    """A validated field definition.

    Built by :func:`gigaxml.config.parse_config`; the dataclass itself performs no
    validation, so library code never constructs one by hand.

    Attributes:
        name: the key the extracted value is reported under.
        raw_path: the path exactly as written in the config, for error messages.
        spec: the parsed path.
        type: the declared type.
        required: when ``True``, a missing value raises
            :class:`~gigaxml.errors.MissingRequiredFieldError` instead of
            yielding ``None``.
    """

    name: str
    raw_path: str
    spec: FieldPathSpec
    type: FieldType
    required: bool


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    """The outcome of extracting one record.

    Attributes:
        values: one entry per configured field; ``None`` for a missing optional
            field. Values are plain Python objects -- never elements.
        multi_matches: how many candidate elements were *discarded* because a
            descent step matched more than one child. A field is absent from this
            mapping when its path was unambiguous. Phase 5's run report uses this
            to warn about configs that silently pick the first of several
            candidates.
    """

    values: dict[str, object]
    multi_matches: dict[str, int]


def parse_field_path(
    path: str,
    namespaces: Mapping[str, str] | None = None,
) -> FieldPathSpec:
    """Parse a field path relative to the record element.

    See the module docstring for the five supported forms. Each segment resolves
    its own namespace prefix, and the default namespace applies to bare *element*
    names but never to attribute names.

    Args:
        path: e.g. ``"@id"``, ``"."``, ``"Name"``, ``"Manufacturer/Name"``,
            ``"Price/@currency"``.
        namespaces: prefix-to-URI map; the empty string is the default namespace.

    Returns:
        The parsed spec.

    Raises:
        FieldPathError: the path is empty, absolute, has an empty segment, puts an
            attribute anywhere but last, names an empty attribute, uses an
            unsupported construct (``..``, ``*``, predicates, functions), or uses
            a namespace prefix that is not in ``namespaces``.
    """
    if not isinstance(path, str) or not path.strip():
        raise FieldPathError(f"field path is empty: {path!r}")

    text = path.strip()
    if text.startswith("/"):
        raise FieldPathError(
            f"field path must be relative to the record element, not absolute: {path!r}; "
            f"a leading '/' or '//' is only meaningful for the record path"
        )
    for marker, description in _UNSUPPORTED_MARKERS:
        if marker in text:
            raise FieldPathError(
                f"field path uses {description}, which Phase 2 does not support: {path!r}"
            )

    if text == ".":
        return FieldPathSpec(segments=(), attribute=None)

    raw_segments = text.split("/")
    if any(not segment for segment in raw_segments):
        raise FieldPathError(f"field path has an empty segment: {path!r}")
    if any(segment == ".." for segment in raw_segments):
        raise FieldPathError(
            f"field path uses a parent step ('..'), which Phase 2 does not support: {path!r}"
        )

    attribute: str | None = None
    if raw_segments[-1].startswith("@"):
        attribute = raw_segments[-1][1:]
        if not attribute:
            raise FieldPathError(f"field path has an empty attribute name: {path!r}")
        raw_segments = raw_segments[:-1]

    for segment in raw_segments:
        if segment.startswith("@"):
            raise FieldPathError(
                f"field path may only read an attribute from its last segment: {path!r}"
            )
    if not raw_segments and attribute is None:
        raise FieldPathError(f"field path names neither an element nor an attribute: {path!r}")

    ns_map: Mapping[str, str] = namespaces or {}
    resolved_attribute = (
        None
        if attribute is None
        else resolve_attribute_name(
            attribute, ns_map, error_cls=FieldPathError, source="field path"
        )
    )
    return FieldPathSpec(
        segments=tuple(
            resolve_segments(raw_segments, ns_map, error_cls=FieldPathError, source="field path")
        ),
        attribute=resolved_attribute,
    )


def coerce_value(text: str, type_: FieldType, field_name: str) -> object:
    """Convert normalised ``text`` to ``type_``.

    Args:
        text: the already-normalised field text.
        type_: the declared type.
        field_name: the configured name, used for the error message.

    Returns:
        A ``str``, ``int``, ``float``, :class:`decimal.Decimal`, ``bool`` or
        :class:`datetime.date`.

    Raises:
        FieldTypeError: the text is not convertible. The exception carries both
            ``field`` and ``raw`` so Phase 5 can write them to ``rejected.jsonl``
            without re-parsing the message.
    """
    if type_ is FieldType.STRING:
        return text

    if type_ is FieldType.INT:
        if not _INTEGER_LITERAL.match(text):
            raise _type_error(field_name, text, type_, "expected a whole number")
        return int(text)

    if type_ is FieldType.FLOAT:
        if not _NUMERIC_LITERAL.match(text):
            raise _type_error(field_name, text, type_, "expected a decimal number")
        return float(text)

    if type_ is FieldType.DECIMAL:
        if not _NUMERIC_LITERAL.match(text):
            raise _type_error(field_name, text, type_, "expected a decimal number")
        return decimal.Decimal(text)

    if type_ is FieldType.BOOL:
        lowered = text.lower()
        if lowered in _BOOL_TRUE:
            return True
        if lowered in _BOOL_FALSE:
            return False
        raise _type_error(
            field_name,
            text,
            type_,
            "expected one of true/false, 1/0, yes/no (case-insensitive)",
        )

    if type_ is FieldType.DATE:
        try:
            return datetime.date.fromisoformat(text)
        except ValueError as exc:
            raise _type_error(field_name, text, type_, f"expected an ISO date ({exc})") from exc

    raise AssertionError(f"unhandled field type {type_!r}")  # pragma: no cover


def _type_error(field_name: str, raw: str, type_: FieldType, detail: str) -> FieldTypeError:
    """Build a :class:`FieldTypeError` that carries the field name and raw value."""
    shown = raw if raw else "<empty>"
    return FieldTypeError(
        f"field {field_name!r} has type {type_.value!r} but its text is not convertible: "
        f"{detail}; raw value {shown!r}",
        field=field_name,
        raw=raw,
    )
