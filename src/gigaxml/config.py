"""The YAML extraction config: which records to read, and how to type them.

A config has three top-level keys::

    record: /catalog/products/product      # or //products/product
    namespaces:
      c: "urn:example:catalog"
    fields:
      product_id:
        path: "@id"
        type: string
      price:
        path: "Price"
        type: decimal
        required: true

**Unknown keys are a hard error at every level.** The tempting alternative --
ignore what you do not recognise -- turns a typo into silent data corruption.
``type: deciaml`` would fall back to the default and emit the price as a string;
``requried: true`` would quietly stop enforcing a field. Both produce a
plausible-looking output file with wrong contents, which is the worst possible
failure mode for an extraction tool. A run that refuses to start is strictly
better.

Parsing is deliberately not schema-library driven: the project's only runtime
dependencies are ``lxml`` and ``pyyaml``, and a validator for three keys does not
justify a third one.

The ``record`` path is parsed by
:func:`gigaxml.parser.streaming.parse_record_path`, so its semantics -- root
anchoring, the ``//`` any-ancestor prefix, per-segment namespace resolution --
are exactly Phase 1.6's and cannot drift. ``namespaces`` applies to both the
record path and every field path.

The parser-free model, validator and file loader live in
:mod:`gigaxml.config_shape` and are re-exported here; this module keeps the
parser import that makes ``gigaxml.config`` parser-transitive.
"""

from __future__ import annotations

from gigaxml.config_shape import (  # noqa: F401
    _TOP_LEVEL_KEYS,
    ErrorPolicy,
    ExtractionConfig,
    load_config,
    parse_config,
)
from gigaxml.errors import ConfigError  # noqa: F401
from gigaxml.parser.streaming import RecordPathSpec, parse_record_path  # noqa: F401

__all__ = [
    "ExtractionConfig",
    "load_config",
    "parse_config",
]
