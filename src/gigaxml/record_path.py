"""Record-path syntax and namespace resolution, without importing a parser.

This is the half of :mod:`gigaxml.parser.streaming` that is pure string work: the
:class:`RecordPathSpec` dataclass, the segment splitter, and the two functions that
resolve a record path into qualified tags. It imports no ``lxml`` and no streaming
reader, so the config layer and the desktop window can parse a record path without
loading a parser into the interface process.

:mod:`gigaxml.parser.streaming` re-exports every name defined here, so existing
imports keep working.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from gigaxml.errors import RecordPathError
from gigaxml.paths import ANY_ANCESTOR_PREFIX, resolve_segments, split_segments

__all__ = [
    "RecordPathSpec",
    "parse_record_path",
    "resolve_record_tags",
]


@dataclass(frozen=True, slots=True)
class RecordPathSpec:
    """A parsed record path: the resolved chain plus how it should be matched.

    Attributes:
        chain: one qualified ``{uri}local`` tag per path segment, outermost first.
        anchored: ``True`` for ``/a/b/c`` -- the open-element stack must equal
            ``chain`` exactly, i.e. the path names the document root. ``False``
            for ``//a/b/c`` -- only the trailing ``len(chain)`` stack entries are
            compared, so any ancestors are accepted.
    """

    chain: tuple[str, ...]
    anchored: bool

    @property
    def leaf_tag(self) -> str:
        """The qualified tag of the record element itself (the final segment)."""
        return self.chain[-1]


def _split_segments(record_path: str) -> list[str]:
    """Split an absolute element path into its non-empty segments.

    The leading ``//`` marker is not a segment, so it disappears here; the
    anchoring decision is made by :func:`parse_record_path`.
    """
    if not record_path.startswith("/"):
        raise RecordPathError(
            f"record_path must be an absolute element path starting with '/': {record_path!r}"
        )
    segments = split_segments(record_path)
    if not segments:
        raise RecordPathError(f"record_path contains no element segments: {record_path!r}")
    return segments


def parse_record_path(
    record_path: str,
    namespaces: Mapping[str, str] | None = None,
) -> RecordPathSpec:
    """Parse ``record_path`` into a resolved chain plus its matching mode.

    Each segment is resolved independently, so a path may mix prefixed and bare
    segments, and the default namespace (the ``""`` key) applies to every bare
    segment. Resolution rules per segment:

    * ``ns:local`` with ``namespaces={"ns": "urn:x"}`` -> ``{urn:x}local``
    * ``local`` with ``namespaces={"": "urn:x"}``     -> ``{urn:x}local``
    * ``local`` with no default namespace             -> ``local``

    Matching mode:

    * a single leading ``/`` -> ``anchored=True``: the open-element stack must
      equal the chain exactly, so the path has to name the document root
    * a leading ``//``       -> ``anchored=False``: only the trailing segments are
      compared, so any ancestors are accepted (XPath-flavoured)

    Args:
        record_path: element path, e.g. ``"/catalog/products/product"`` or
            ``"//products/product"``.
        namespaces: prefix-to-URI map; the empty string is the default namespace.

    Returns:
        The resolved chain and whether it is anchored at the root.

    Raises:
        RecordPathError: the path is relative, has no segments (``"/"``, ``"//"``),
            contains an invalid XML name, or uses a prefix that is not present in
            ``namespaces``.
    """
    anchored = not record_path.startswith(ANY_ANCESTOR_PREFIX)
    return RecordPathSpec(
        chain=tuple(resolve_record_tags(record_path, namespaces)),
        anchored=anchored,
    )


def resolve_record_tags(
    record_path: str,
    namespaces: Mapping[str, str] | None = None,
) -> list[str]:
    """Resolve every segment of ``record_path`` into a qualified tag.

    The anchoring marker is not part of the chain, so ``"/a/b"`` and ``"//a/b"``
    resolve to the same list. Use :func:`parse_record_path` when you also need to
    know which matching mode the path asks for -- that is what it calls.

    The per-segment work is shared with field paths; see :mod:`gigaxml.paths`.

    Args:
        record_path: element path, with or without the ``//`` prefix.
        namespaces: prefix-to-URI map; the empty string is the default namespace.

    Returns:
        One qualified tag per segment, outermost first.

    Raises:
        RecordPathError: the path is malformed, a segment is not a valid XML
            name, or a prefix used by the path is not present in ``namespaces``.
    """
    return resolve_segments(
        _split_segments(record_path),
        namespaces or {},
        error_cls=RecordPathError,
        source="record_path",
    )
