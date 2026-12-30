"""The parser-free config model, validation and YAML helpers.

This is the half of :mod:`gigaxml.config` that never imports a parser: the
:class:`ErrorPolicy` enum, the :class:`ExtractionConfig` dataclass, the strict
:func:`parse_config` validator, and the pure mapping/YAML helpers the web workbench
uses (:func:`normalize_config`, :func:`render_config_yaml`, :func:`parse_config_text`).

:mod:`gigaxml.config` re-exports the config model and validator and keeps
:func:`~gigaxml.config.load_config` (which reads a YAML file), so existing imports
keep working. The desktop window and the web process import this module instead,
which is what lets them validate a config without loading ``lxml``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Final

import yaml

from gigaxml.errors import ConfigError
from gigaxml.field_shape import FieldConfig, FieldType, parse_field_path
from gigaxml.record_path import RecordPathSpec, parse_record_path

__all__ = [
    "ConfigValidationError",
    "ErrorPolicy",
    "ExtractionConfig",
    "load_config",
    "normalize_config",
    "parse_config",
    "parse_config_text",
    "render_config_yaml",
]

#: Keys allowed at the top level of a config document.
#:
#: ``version`` is optional and only ever ``1``: a config without it is this project's own
#: format from before versioning, and must keep loading forever. It is checked separately
#: by :func:`_parse_version` rather than merely allowed here -- admitting the key without
#: checking it would let ``version: 2`` load as version 1. See ``CONFIG-FORMAT.md``.
_TOP_LEVEL_KEYS: Final = frozenset(
    {"record", "namespaces", "fields", "on_error", "schema", "version"}
)

#: Keys allowed inside one entry of ``fields``.
_FIELD_KEYS: Final = frozenset({"path", "type", "required"})

#: The policy a config gets when it does not declare one.
_DEFAULT_ERROR_POLICY: Final = "abort"

#: The type a field gets when it does not declare one.
_DEFAULT_FIELD_TYPE: Final = FieldType.STRING

#: Supported type names, for error messages.
_TYPE_NAMES: Final = {field_type.value: field_type for field_type in FieldType}


class _UniqueKeyLoader(yaml.SafeLoader):
    """A SafeLoader that refuses duplicate mapping keys instead of keeping the last.

    PyYAML's default constructor silently overwrites a repeated key. A copied config
    block with the same field name twice would then extract the wrong path with no
    warning at all -- exactly the silent data corruption the strict key rules exist
    to prevent.
    """

    def construct_mapping(self, node: object, deep: bool = False) -> dict[object, object]:
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, f"expected a mapping node, but found {type(node).__name__}", None
            )
        self.flatten_mapping(node)
        mapping: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key {key!r}",
                    key_node.start_mark,
                ) from exc
            if key in mapping:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def load_yaml_text(text: str) -> object:
    """Parse YAML text with duplicate mapping keys refused."""
    return yaml.load(text, Loader=_UniqueKeyLoader)


class ConfigValidationError(ConfigError):
    """A config mapping or YAML document the web workbench will not hand to the CLI."""


class ErrorPolicy(Enum):
    """What a run does when one record cannot be extracted.

    ``ABORT`` is the default, and is the behaviour this tool has always had: the
    first unconvertible value or missing required field ends the run, with a
    non-zero exit code and whatever rows had already been flushed left on disk.

    ``QUARANTINE`` is the opt-in alternative for the case the default is worst at --
    a multi-gigabyte file where a handful of records are malformed. It writes each
    rejected record to a rejection log, keeps going, and exits 0; the count and the
    log's path go into the run report. It is deliberately **not** the default:
    quietly skipping records is a way to produce a file that looks complete and is
    missing rows, and that decision belongs to whoever asked for the extraction.
    """

    ABORT = "abort"
    QUARANTINE = "quarantine"

    @classmethod
    def from_name(cls, name: str) -> ErrorPolicy:
        """Look up a policy by its config name.

        Raises:
            ConfigError: ``name`` is not a known policy.
        """
        try:
            return cls(name.strip().lower())
        except ValueError as exc:
            known = sorted(member.value for member in cls)
            raise ConfigError(
                f"unsupported on_error value {name!r}; supported values are {known}"
            ) from exc


@dataclass(frozen=True, slots=True)
class ExtractionConfig:
    """A validated extraction config.

    Attributes:
        record_path: the record path exactly as written.
        record_spec: its parsed form, including the anchoring mode.
        namespaces: prefix-to-URI map; the empty string key is the default
            namespace. Shared by the record path and every field path.
        fields: the validated field definitions, in config order.
        on_error: what to do when one record cannot be extracted. Defaults to
            :attr:`ErrorPolicy.ABORT`.
        schema: path to an XSD whose declared types override the ones written in
            the config, or ``None`` for none. Read through
            :mod:`gigaxml.xsd`, which imports the optional ``xmlschema`` package
            lazily and is **not** imported by the parser: the streaming reader is
            unchanged whether this is set or not, which is the whole point.
    """

    record_path: str
    record_spec: RecordPathSpec
    namespaces: dict[str, str]
    fields: tuple[FieldConfig, ...]
    on_error: ErrorPolicy = ErrorPolicy.ABORT
    schema: str | None = None

    @property
    def field_names(self) -> tuple[str, ...]:
        """The configured field names, in config order."""
        return tuple(field.name for field in self.fields)


def load_config(path: str | Path) -> ExtractionConfig:
    """Read and validate a YAML config file.

    Args:
        path: the ``.yaml``/``.yml`` file to read.

    Returns:
        The validated config.

    Raises:
        ConfigError: the file cannot be read, is not valid YAML, or does not
            satisfy :func:`parse_config`.
    """
    location = Path(path)
    try:
        # utf-8-sig, not utf-8: a byte-order mark would otherwise survive as
        # U+FEFF and turn the first key into "\ufeffrecord", producing a baffling
        # "unknown key" error on a file that looks perfectly fine.
        text = location.read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise ConfigError(f"config file {str(location)!r} is not valid UTF-8: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"cannot read config file {str(location)!r}: {exc}") from exc

    try:
        data = load_yaml_text(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"config file {str(location)!r} is not valid YAML: {exc}") from exc

    if data is None:
        raise ConfigError(f"config file {str(location)!r} is empty")

    return parse_config(data, source=str(location))


def parse_config(data: object, *, source: str = "<config>") -> ExtractionConfig:
    """Validate an already-loaded config mapping.

    Args:
        data: the decoded YAML document, normally a ``dict``.
        source: a label used in error messages, normally the file path.

    Returns:
        The validated config.

    Raises:
        ConfigError: an unknown key, a missing or mistyped ``record``/``fields``,
            a field without ``path``, an unsupported ``type`` name, a
            non-boolean ``required``, a malformed ``namespaces`` block, or an
            ``on_error`` value that is not a supported policy.
        gigaxml.errors.RecordPathError: ``record`` is not a valid record path.
            Propagated rather than re-wrapped: it already names the offending
            path and explains anchoring, and wrapping it would only bury that.
        gigaxml.errors.FieldPathError: a field ``path`` is not a valid relative
            path. Propagated for the same reason.
    """
    if not isinstance(data, Mapping):
        raise ConfigError(
            f"{source} must contain a mapping at the top level, got {type(data).__name__}"
        )

    _reject_unknown_keys(data.keys(), _TOP_LEVEL_KEYS, "the top level", source)
    _parse_version(data, source)

    record_path = data.get("record")
    if not isinstance(record_path, str) or not record_path.strip():
        raise ConfigError(
            f"{source} must set 'record' to a non-empty element path string, got {record_path!r}"
        )
    record_path = record_path.strip()

    namespaces = _parse_namespaces(data.get("namespaces"), source)
    fields = _parse_fields(data.get("fields"), namespaces, source)
    on_error = _parse_error_policy(data.get("on_error"), source)
    schema = _parse_schema(data.get("schema"), source)

    return ExtractionConfig(
        record_path=record_path,
        record_spec=parse_record_path(record_path, namespaces or None),
        namespaces=namespaces,
        fields=fields,
        on_error=on_error,
        schema=schema,
    )


def normalize_config(payload: object, *, source: str = "<config>") -> dict[str, object]:
    """Validate a config mapping and return it in the order the YAML is written.

    The shape, key, type, namespace and policy rules are the CLI's own, with the same
    messages; the web workbench deliberately does not parse the record or field paths
    here, because a path the CLI rejects should surface as the child's error when a run
    starts rather than as a form-validation error. The returned mapping is the canonical
    form the fields page edits: ``version: 1`` first, then ``record``, optional
    ``namespaces``, optional ``on_error``, ``fields`` and optional ``schema``. Explicit
    ``type``/``required`` entries are preserved; absent ones stay absent.
    """
    try:
        if not isinstance(payload, Mapping):
            raise ConfigError(
                f"{source} must contain a mapping at the top level, got {type(payload).__name__}"
            )
        _reject_unknown_keys(payload.keys(), _TOP_LEVEL_KEYS, "the top level", source)
        _parse_version(payload, source)

        record = payload.get("record")
        if not isinstance(record, str) or not record.strip():
            raise ConfigError(
                f"{source} must set 'record' to a non-empty element path string, got {record!r}"
            )
        record = record.strip()

        namespaces = _parse_namespaces(payload.get("namespaces"), source)
        on_error = _parse_error_policy(payload.get("on_error"), source)
        schema = _parse_schema(payload.get("schema"), source)

        raw_fields = payload.get("fields")
        if raw_fields is None:
            raise ConfigError(f"{source} must define 'fields'")
        if not isinstance(raw_fields, Mapping):
            raise ConfigError(
                f"'fields' in {source} must be a mapping of field name to definition, "
                f"got {type(raw_fields).__name__}"
            )
        if not raw_fields:
            raise ConfigError(f"'fields' in {source} is empty; nothing would be extracted")

        cleaned_fields: dict[str, dict[str, object]] = {}
        for name, definition in raw_fields.items():
            if not isinstance(name, str) or not name:
                raise ConfigError(f"field name {name!r} in {source} must be a non-empty string")
            where = f"field {name!r}"
            if not isinstance(definition, Mapping):
                raise ConfigError(
                    f"{where} in {source} must be a mapping with at least a 'path', "
                    f"got {type(definition).__name__}"
                )
            _reject_unknown_keys(definition.keys(), _FIELD_KEYS, where, source)
            raw_path = definition.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ConfigError(f"{where} in {source} must set 'path' to a non-empty string")
            entry: dict[str, object] = {"path": raw_path.strip()}
            raw_type = definition.get("type")
            if raw_type is not None:
                if not isinstance(raw_type, str) or raw_type not in _TYPE_NAMES:
                    raise ConfigError(
                        f"{where} in {source} declares unsupported type {raw_type!r}; "
                        f"supported types are {sorted(_TYPE_NAMES)}"
                    )
                entry["type"] = raw_type
            required = definition.get("required", False)
            if not isinstance(required, bool):
                raise ConfigError(
                    f"{where} in {source} must set 'required' to true or false, got {required!r}"
                )
            if "required" in definition and definition["required"] is not None:
                entry["required"] = required
            cleaned_fields[name] = entry
    except ConfigError as exc:
        raise ConfigValidationError(str(exc)) from exc

    normalized: dict[str, object] = {"version": 1, "record": record}
    if namespaces:
        normalized["namespaces"] = namespaces
    if payload.get("on_error") is not None:
        normalized["on_error"] = on_error.value
    normalized["fields"] = cleaned_fields
    if schema is not None:
        normalized["schema"] = schema
    return normalized


def render_config_yaml(config: object) -> str:
    """The YAML text for a validated config mapping."""
    normalized = normalize_config(config)
    return yaml.safe_dump(normalized, sort_keys=False, allow_unicode=True, default_flow_style=False)


def parse_config_text(text: str) -> dict[str, object]:
    """Parse YAML config text into a validated mapping."""
    if not isinstance(text, str) or not text.strip():
        raise ConfigValidationError("config is empty")
    try:
        payload = load_yaml_text(text)
    except yaml.YAMLError as exc:
        raise ConfigValidationError(f"invalid YAML: {exc}") from exc
    if payload is None:
        raise ConfigValidationError("config is empty")
    return normalize_config(payload)


def _parse_schema(raw: object, source: str) -> str | None:
    """Validate the optional ``schema`` key.

    Only its *shape* is checked here. Whether the file exists, whether it parses, and
    whether it declares the record element are all answered when the types are actually
    wanted, so that a config can be loaded and printed on a machine without the
    optional dependency installed -- which is most machines, and all of CI.
    """
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"{source} must set 'schema' to a path string, got {raw!r}")
    return raw.strip()


def _parse_error_policy(raw: object, source: str) -> ErrorPolicy:
    """Validate the optional ``on_error`` key into a policy."""
    if raw is None:
        return ErrorPolicy(_DEFAULT_ERROR_POLICY)
    if not isinstance(raw, str):
        raise ConfigError(
            f"{source} must set 'on_error' to a string, got {type(raw).__name__}; "
            f"supported values are {sorted(member.value for member in ErrorPolicy)}"
        )
    return ErrorPolicy.from_name(raw)


def _reject_unknown_keys(
    keys: Iterable[object], allowed: frozenset[str], where: str, source: str
) -> None:
    """Fail on any key that is not in ``allowed``.

    See the module docstring: silently ignoring an unrecognised key is how a
    typo becomes wrong data instead of a failed run.
    """
    unknown = sorted(str(key) for key in keys if key not in allowed)
    if unknown:
        raise ConfigError(
            f"unknown key(s) {unknown} in {where} of {source}; allowed keys are {sorted(allowed)}"
        )


def _parse_version(data: Mapping[str, object], source: str) -> None:
    """Check the optional ``version`` key, which is allowed but not assumed.

    Absent means a config written before this key existed -- the common case, and it has
    to keep loading. Present means a claim about which format the file uses, and a claim
    is checked rather than taken: only ``1`` is read, anything else is refused instead of
    being read as 1.

    **A version that is accepted without being understood is the failure this avoids.**
    ``version: 2`` loaded as version 1 would parse a future document under today's rules
    and report success -- the silent misreading the rest of this module's validation
    exists to prevent.

    **The refusal is worded differently from an unknown key, on purpose.** A config with
    a stray key wants the key removed; a config declaring a version this build does not
    read wants the *value* changed (or the key removed if it predates versioning). One
    message cannot tell a reader which of those two to do.

    The value is checked by type, not compared: ``True == 1`` and ``1.0 == 1`` are both
    true in Python, so ``version != 1`` would admit a boolean and a float -- which is
    the same defect the manifest reader had before M2.
    """
    if "version" not in data:
        return
    version = data["version"]
    if type(version) is int and version == 1:
        return
    raise ConfigError(
        f"{source} declares config version {version!r}, but this build reads version 1. "
        f"Set 'version: 1', or remove the key if the file predates versioning."
    )


def _parse_namespaces(raw: object, source: str) -> dict[str, str]:
    """Validate the optional ``namespaces`` block into a prefix-to-URI map."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ConfigError(
            f"'namespaces' in {source} must be a mapping of prefix to URI, got {type(raw).__name__}"
        )

    namespaces: dict[str, str] = {}
    for prefix, uri in raw.items():
        if not isinstance(prefix, str):
            raise ConfigError(f"namespace prefix {prefix!r} in {source} must be a string")
        if not isinstance(uri, str) or not uri:
            raise ConfigError(
                f"namespace prefix {prefix!r} in {source} must map to a non-empty URI "
                f"string, got {uri!r}"
            )
        namespaces[prefix] = uri
    return namespaces


def _parse_fields(
    raw: object,
    namespaces: Mapping[str, str],
    source: str,
) -> tuple[FieldConfig, ...]:
    """Validate the ``fields`` block into field definitions, in config order."""
    if raw is None:
        raise ConfigError(f"{source} must define 'fields'")
    if not isinstance(raw, Mapping):
        raise ConfigError(
            f"'fields' in {source} must be a mapping of field name to definition, "
            f"got {type(raw).__name__}"
        )
    if not raw:
        raise ConfigError(f"'fields' in {source} is empty; nothing would be extracted")

    fields: list[FieldConfig] = []
    for name, definition in raw.items():
        if not isinstance(name, str) or not name:
            raise ConfigError(f"field name {name!r} in {source} must be a non-empty string")
        fields.append(_parse_field(name, definition, namespaces, source))
    return tuple(fields)


def _parse_field(
    name: str,
    definition: object,
    namespaces: Mapping[str, str],
    source: str,
) -> FieldConfig:
    """Validate one entry of ``fields``."""
    where = f"field {name!r}"
    if not isinstance(definition, Mapping):
        raise ConfigError(
            f"{where} in {source} must be a mapping with at least a 'path', "
            f"got {type(definition).__name__}"
        )
    _reject_unknown_keys(definition.keys(), _FIELD_KEYS, where, source)

    raw_path = definition.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ConfigError(f"{where} in {source} must set 'path' to a non-empty string")

    raw_type = definition.get("type")
    if raw_type is None:
        field_type = _DEFAULT_FIELD_TYPE
    elif isinstance(raw_type, str) and raw_type in _TYPE_NAMES:
        field_type = _TYPE_NAMES[raw_type]
    else:
        raise ConfigError(
            f"{where} in {source} declares unsupported type {raw_type!r}; "
            f"supported types are {sorted(_TYPE_NAMES)}"
        )

    required = definition.get("required", False)
    if not isinstance(required, bool):
        raise ConfigError(
            f"{where} in {source} must set 'required' to true or false, got {required!r}"
        )

    return FieldConfig(
        name=name,
        raw_path=raw_path.strip(),
        spec=parse_field_path(raw_path, namespaces or None),
        type=field_type,
        required=required,
    )
