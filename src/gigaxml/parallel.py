"""Opt-in parallel chunk extraction for local, known-shape XML files.

The default ``extract`` path is untouched: ``--workers 1`` runs the existing
single-process reader and writer. With ``--workers N`` the parent scans byte offsets at
record boundaries, each worker parses one bounded chunk through the normal
:class:`~gigaxml.parser.streaming.StreamingRecordReader` and full
:func:`~gigaxml.fields.extract_record`, and the parent merges shards in document order.

The scanner has a fast path for plain UTF-8 records and a general path for namespaces,
comments, CDATA, processing instructions and nested same-name elements. DTD/entity
markup, stdin, gzip, checkpoint/resume and unsupported encodings are refused rather than
silently falling back. Memory is bounded per worker; budget roughly
:data:`MEMORY_BUDGET_MIB_PER_WORKER` MiB per worker plus the parent.
"""

from __future__ import annotations

import contextlib
import csv
import io
import multiprocessing
import os
import pickle
import re
import shutil
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from xml.parsers import expat

from lxml import etree

from gigaxml.config_shape import ErrorPolicy, ExtractionConfig
from gigaxml.errors import (
    CheckpointError,
    ConfigError,
    FieldTypeError,
    GigaXMLError,
    MissingRequiredFieldError,
    RecordPathError,
    WriterError,
)
from gigaxml.fields import extract_record
from gigaxml.parser.streaming import StreamingRecordReader
from gigaxml.run import ProgressReporter, RejectionLog, RunStats
from gigaxml.run_shape import DEFAULT_REJECTION_FILENAME, QUARANTINABLE
from gigaxml.writers import PARTIAL_SUFFIX, RowWriter, WriterFormat, create_writer

__all__ = [
    "MAX_WORKERS",
    "MEMORY_BUDGET_MIB_PER_WORKER",
    "Chunk",
    "ChunkResult",
    "MergedRejections",
    "ParallelOutcome",
    "ParallelOutput",
    "iter_chunk_results",
    "resolve_workers",
    "run_parallel_extract",
    "scan_chunks",
    "validate_parallel_request",
]

#: Hard cap on worker processes. Sixteen workers measured ~558 MiB tree peak on s400.
MAX_WORKERS = 16

#: Rough per-worker memory budget used for documentation and capacity planning.
MEMORY_BUDGET_MIB_PER_WORKER = 35

_TAG_RE = re.compile(rb"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", re.S)
_ATTR_RE = re.compile(rb"""([A-Za-z_][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_XML_DECL_RE = re.compile(rb"""<\?xml[^>]*encoding\s*=\s*["']([^"']+)["']""", re.I)
_GZIP_SUFFIXES = (".gz", ".gzip")
_SUPPORTED_ENCODINGS = {
    "utf-8": "utf-8",
    "utf8": "utf-8",
    "us-ascii": "us-ascii",
    "ascii": "us-ascii",
    "iso-8859-1": "iso-8859-1",
    "latin-1": "iso-8859-1",
    "windows-1252": "windows-1252",
    "cp1252": "windows-1252",
}


class _FallbackError(Exception):
    """The fast scanner cannot prove this document is plain; use the general scanner."""


@dataclass(frozen=True, slots=True)
class Ancestor:
    """One open ancestor element: its raw name and its original start tag bytes."""

    raw_name: str
    start_tag: bytes


@dataclass(frozen=True, slots=True)
class Chunk:
    """A byte range containing complete records and the ancestors that wrap them."""

    index: int
    byte_start: int
    byte_end: int
    record_count: int
    start_index: int
    ancestors: tuple[Ancestor, ...]
    encoding: str


@dataclass(slots=True)
class ChunkResult:
    """What one worker did, including a serialised failure if it failed."""

    index: int
    rows: int
    records: int
    rejected: int
    error: dict[str, object] | None = None


@dataclass(slots=True)
class ParallelOutcome:
    """The merged result the CLI turns into a report and exit code."""

    writer: ParallelOutput | RowWriter | None
    rejections: MergedRejections
    stats: RunStats
    error: BaseException | None = None


class ParallelOutput:
    """Writer-like view of a byte-merged CSV or JSONL output."""

    def __init__(self, path: Path, partial: Path, rows_written: int = 0) -> None:
        self.path = path
        self.partial_path = partial
        self.rows_written = rows_written
        self.published = False

    @property
    def rows_accepted(self) -> int:
        return self.rows_written


class MergedRejections:
    """Rejection-log view after shard logs were merged in chunk order."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.count = 0
        self._written = False

    @property
    def written_path(self) -> Path | None:
        return self.path if self._written else None

    @property
    def total(self) -> int:
        return self.count

    def append_shard(self, shard: Path) -> None:
        if not shard.is_file() or shard.stat().st_size == 0:
            return
        mode = "ab" if self._written else "wb"
        with shard.open("rb") as source, self.path.open(mode) as target:
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                target.write(block)
                self.count += block.count(b"\n")
        self._written = True

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def __enter__(self) -> MergedRejections:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


def resolve_workers(requested: int) -> int:
    """Cap a requested worker count at :data:`MAX_WORKERS` and the CPU count."""
    if requested < 1:
        raise ConfigError(f"--workers must be at least 1, got {requested!r}")
    cpu = os.cpu_count() or 1
    return max(1, min(requested, MAX_WORKERS, cpu))


def validate_parallel_request(args: object, config: ExtractionConfig) -> None:
    """Refuse combinations parallel mode cannot honour, before touching output."""
    workers = int(getattr(args, "workers", 1))
    if workers < 1:
        raise ConfigError(f"--workers must be at least 1, got {workers!r}")
    if getattr(args, "checkpoint_every", None) is not None or getattr(args, "resume", False):
        raise CheckpointError(
            "--workers >1 cannot be combined with --checkpoint-every or --resume: "
            "parallel chunks do not have checkpoint offsets yet"
        )
    source = Path(str(args.source))
    if str(args.source) == "-":
        raise ConfigError(
            "--workers >1 needs a local regular file; standard input is not supported"
        )
    if source.suffix.lower() in _GZIP_SUFFIXES:
        raise ConfigError("--workers >1 does not support gzip input; use --workers 1")
    if not source.is_file():
        raise ConfigError(f"--workers >1 needs an existing regular file: {str(source)!r}")
    if len(config.record_spec.chain) < 2:
        raise ConfigError(
            "--workers >1 needs a record path nested inside a root element; "
            f"{config.record_path!r} has only one segment"
        )


class _Window:
    """A bounded sliding byte window over a file, rejecting special markup."""

    def __init__(self, handle: IO[bytes], base: int, block_size: int) -> None:
        self.handle = handle
        self.base = base
        self.block_size = block_size
        self.buf = b""
        self.eof = False
        self._marker_overlap = b""

    def fill(self, min_bytes: int) -> None:
        while not self.eof and len(self.buf) < min_bytes:
            block = self.handle.read(self.block_size)
            if not block:
                self.eof = True
                continue
            if b"<!" in block or b"<?" in block or b"xmlns" in block:
                raise _FallbackError
            if self._marker_overlap:
                edge = self._marker_overlap + block[:8]
                if b"<!" in edge or b"<?" in edge or b"xmlns" in edge:
                    raise _FallbackError
            self._marker_overlap = (self._marker_overlap + block)[-8:]
            self.buf += block

    def discard(self, count: int) -> None:
        self.buf = self.buf[count:]
        self.base += count


def _next_start(buf: bytes | bytearray, pos: int, token: bytes, token_len: int) -> int:
    while True:
        index = buf.find(token, pos)
        if index < 0:
            return -1
        if index + token_len >= len(buf):
            return index
        char = buf[index + token_len : index + token_len + 1]
        if char.isspace() or char in (b">", b"/"):
            return index
        pos = index + 1


def _has_unclosed_start(buf: bytes | bytearray, pos: int, token: bytes, token_len: int) -> bool:
    while True:
        index = buf.find(token, pos)
        if index < 0:
            return False
        if index + token_len >= len(buf):
            return True
        char = buf[index + token_len : index + token_len + 1]
        if char.isspace() or char in (b">", b"/"):
            return True
        pos = index + 1


@dataclass(slots=True)
class _SegmentScan:
    chunks: list[Chunk]
    fallback: bool = False


def _scan_segment(
    source: str,
    seg_start: int,
    seg_end: int,
    start_token: bytes,
    end_token: bytes,
    ancestors: tuple[Ancestor, ...],
    target: int,
    block: int,
) -> _SegmentScan:
    token_len = len(start_token)
    end_len = len(end_token)
    chunks: list[Chunk] = []
    current: list[int] | None = None
    records = 0
    try:
        with Path(source).open("rb") as handle:
            handle.seek(seg_start)
            window = _Window(handle, seg_start, block)
            window.fill(token_len + 1)
            pos = 0
            while True:
                idx = _next_start(window.buf, pos, start_token, token_len)
                if idx < 0:
                    if window.eof:
                        return _SegmentScan(chunks)
                    keep = token_len - 1
                    cut = max(pos, len(window.buf) - keep)
                    window.discard(cut)
                    pos = 0
                    window.fill(keep + 1)
                    continue
                if idx + token_len >= len(window.buf) and not window.eof:
                    window.fill(idx + token_len + 1)
                    continue
                char = window.buf[idx + token_len : idx + token_len + 1]
                if not (char.isspace() or char in (b">", b"/")):
                    if idx + token_len >= len(window.buf) and window.eof:
                        return _SegmentScan(chunks, True)
                    pos = idx + 1
                    continue
                break
            gap_start: int | None = None
            while True:
                if window.base + idx >= seg_end:
                    break
                while True:
                    gt = window.buf.find(b">", idx)
                    if gt < 0:
                        if window.eof:
                            return _SegmentScan(chunks, True)
                        window.fill(len(window.buf) + 1)
                        continue
                    tag = window.buf[idx:gt]
                    if (tag.count(b'"') + tag.count(b"'")) & 1:
                        return _SegmentScan(chunks, True)
                    if tag.endswith(b"/"):
                        return _SegmentScan(chunks, True)
                    break
                while True:
                    end = window.buf.find(end_token, gt)
                    if end < 0:
                        if window.eof:
                            return _SegmentScan(chunks, True)
                        if len(window.buf) - idx > 8 * 1024 * 1024:
                            return _SegmentScan(chunks, True)
                        window.fill(len(window.buf) + 1)
                        continue
                    break
                if window.buf.find(start_token, gt, end) != -1:
                    return _SegmentScan(chunks, True)
                if gap_start is not None and idx > gap_start and window.buf[gap_start:idx].strip():
                    return _SegmentScan(chunks, True)
                rec_start = window.base + idx
                rec_end = window.base + end + end_len
                records += 1
                if current is None:
                    current = [rec_start, rec_end, 1, records - 1]
                elif rec_end - current[0] >= target:
                    chunks.append(
                        Chunk(0, current[0], current[1], current[2], current[3], ancestors, "utf-8")
                    )
                    current = [rec_start, rec_end, 1, records - 1]
                else:
                    current[1] = rec_end
                    current[2] += 1
                pos = end + end_len
                if pos > block:
                    window.discard(pos)
                    pos = 0
                gap_start = pos
                while True:
                    idx = _next_start(window.buf, pos, start_token, token_len)
                    if idx < 0:
                        if window.eof:
                            idx = len(window.buf)
                            break
                        keep = token_len - 1
                        cut = max(pos, len(window.buf) - keep)
                        window.discard(cut)
                        pos = 0
                        gap_start = 0
                        window.fill(keep + 1)
                        continue
                    if idx + token_len >= len(window.buf) and not window.eof:
                        window.fill(idx + token_len + 1)
                        continue
                    char = window.buf[idx + token_len : idx + token_len + 1]
                    if not (char.isspace() or char in (b">", b"/")):
                        if idx + token_len >= len(window.buf) and window.eof:
                            return _SegmentScan(chunks, True)
                        pos = idx + 1
                        continue
                    break
                if idx >= len(window.buf):
                    break
            if current is not None:
                chunks.append(
                    Chunk(0, current[0], current[1], current[2], current[3], ancestors, "utf-8")
                )
            return _SegmentScan(chunks)
    except _FallbackError:
        return _SegmentScan([], True)


def _gap_is_whitespace(source: Path, start: int, end: int) -> bool:
    if end <= start:
        return True
    with source.open("rb") as handle:
        handle.seek(start)
        remaining = end - start
        while remaining > 0:
            block = handle.read(min(1024 * 1024, remaining))
            if not block or block.strip():
                return False
            remaining -= len(block)
    return True


class _FastScanner:
    """Byte-offset scanner for plain UTF-8 records without namespaces or markup."""

    def __init__(self, source: Path, config: ExtractionConfig, workers: int) -> None:
        spec = config.record_spec
        if not spec.anchored or len(spec.chain) < 2 or config.namespaces:
            raise _FallbackError
        leaf = spec.leaf_tag
        if leaf.startswith("{"):
            raise _FallbackError
        self._source = source
        self._chain = spec.chain
        self._leaf = leaf.encode("utf-8")
        self._start_token = b"<" + self._leaf
        self._end_token = b"</" + self._leaf + b">"
        size = source.stat().st_size
        self._target = max(256 * 1024, size // max(1, min(workers * 2, 32)))
        self._block = 2 * 1024 * 1024

    def _start_offset(self) -> int:
        with self._source.open("rb") as handle:
            head = handle.read(4096)
        if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
            raise ConfigError("--workers >1 does not support UTF-16/UTF-32 input")
        start = 3 if head.startswith(b"\xef\xbb\xbf") else 0
        if head[start : start + 5] == b"<?xml":
            end = head.find(b"?>", start)
            if end < 0:
                raise _FallbackError
            match = _XML_DECL_RE.search(head[start:end])
            if match:
                encoding = match.group(1).decode("ascii", "replace").strip().lower()
                if encoding not in ("utf-8", "utf8", "us-ascii", "ascii"):
                    raise _FallbackError
            start = end + 2
        return start

    def _parse_prefix(self, prefix: bytes) -> tuple[Ancestor, ...]:
        if len(prefix) > 4 * 1024 * 1024:
            raise _FallbackError
        stack: list[tuple[bytes, bytes]] = []
        last_end = 0
        for match in _TAG_RE.finditer(prefix):
            if prefix[last_end : match.start()].strip() and not stack:
                raise _FallbackError
            tag = bytes(match.group(0))
            if tag.startswith(b"</"):
                raw = tag[2:-1].strip()
                if not stack or stack[-1][0] != raw:
                    raise _FallbackError
                stack.pop()
            elif tag.startswith((b"<?", b"<!")):
                raise _FallbackError
            else:
                inner = tag[1:-1]
                if inner.endswith(b"/"):
                    raise _FallbackError
                raw = inner.split(None, 1)[0] if inner else b""
                if not raw:
                    raise _FallbackError
                stack.append((raw, tag))
            last_end = match.end()
        if prefix[last_end:].strip():
            raise _FallbackError
        expected = tuple(segment.encode("utf-8") for segment in self._chain[:-1])
        if tuple(raw for raw, _tag in stack) != expected:
            raise _FallbackError
        return tuple(Ancestor(raw.decode("utf-8"), tag) for raw, tag in stack)

    @staticmethod
    def _boundary_ok(buf: bytes | bytearray, index: int) -> bool:
        if index >= len(buf):
            return False
        char = buf[index : index + 1]
        return char.isspace() or char in (b">", b"/")

    def scan(self) -> list[Chunk]:
        start = self._start_offset()
        chunks: list[Chunk] = []
        token_len = len(self._start_token)
        end_len = len(self._end_token)
        with self._source.open("rb") as handle:
            handle.seek(start)
            window = _Window(handle, start, self._block)
            window.fill(token_len + 1)
            pos = 0
            records = 0
            current: list[int] | None = None
            last_end = start
            ancestors: tuple[Ancestor, ...] | None = None
            while True:
                end = window.buf.find(self._end_token, pos)
                if end < 0:
                    if window.eof:
                        if _has_unclosed_start(window.buf, pos, self._start_token, token_len):
                            raise _FallbackError
                        break
                    next_start = _next_start(window.buf, pos, self._start_token, token_len)
                    if next_start < 0:
                        keep = max(token_len, end_len) - 1
                        cut = max(pos, len(window.buf) - keep)
                        window.discard(cut)
                        pos = 0
                        window.fill(keep + 1)
                        continue
                    if len(window.buf) - next_start > 8 * 1024 * 1024:
                        raise _FallbackError
                    window.fill(len(window.buf) + 1)
                    continue
                start_idx = window.buf.rfind(self._start_token, pos, end)
                if start_idx < 0:
                    raise _FallbackError
                if start_idx + token_len >= len(window.buf) and not window.eof:
                    window.fill(start_idx + token_len + 1)
                    continue
                boundary = window.buf[start_idx + token_len : start_idx + token_len + 1]
                if not (boundary.isspace() or boundary in (b">", b"/")):
                    raise _FallbackError
                if ancestors is None:
                    ancestors = self._parse_prefix(window.buf[:start_idx])
                elif start_idx > pos and window.buf[pos:start_idx].strip():
                    raise _FallbackError
                gt = window.buf.find(b">", start_idx, end)
                if gt < 0:
                    raise _FallbackError
                tag = window.buf[start_idx:gt]
                if (tag.count(b'"') + tag.count(b"'")) & 1:
                    raise _FallbackError
                if tag.endswith(b"/"):
                    raise _FallbackError
                rec_start = window.base + start_idx
                rec_end = window.base + end + end_len
                records += 1
                last_end = rec_end
                if current is None:
                    current = [rec_start, rec_end, 1, records - 1]
                elif rec_end - current[0] >= self._target:
                    chunks.append(
                        Chunk(
                            len(chunks),
                            current[0],
                            current[1],
                            current[2],
                            current[3],
                            ancestors,
                            "utf-8",
                        )
                    )
                    current = [rec_start, rec_end, 1, records - 1]
                else:
                    current[1] = rec_end
                    current[2] += 1
                pos = end + end_len
                if pos > self._block:
                    window.discard(pos)
                    pos = 0
            if current is not None:
                assert ancestors is not None
                chunks.append(
                    Chunk(
                        len(chunks),
                        current[0],
                        current[1],
                        current[2],
                        current[3],
                        ancestors,
                        "utf-8",
                    )
                )
            if not chunks:
                return []
        assert ancestors is not None
        self._validate_tail(last_end, ancestors)
        return chunks

    def scan_parallel(self, workers: int) -> list[Chunk]:
        start = self._start_offset()
        size = self._source.stat().st_size
        token_len = len(self._start_token)
        with self._source.open("rb") as handle:
            handle.seek(start)
            head = handle.read(4 * 1024 * 1024 + token_len)
        if b"<!" in head or b"<?" in head or b"xmlns" in head:
            raise _FallbackError
        first_idx = _next_start(head, 0, self._start_token, token_len)
        if first_idx < 0:
            raise _FallbackError
        ancestors = self._parse_prefix(head[:first_idx])
        first_record_start = start + first_idx
        segment_count = min(workers * 4, max(1, (size - start) // (2 * 1024 * 1024)))
        segment_count = max(1, min(segment_count, 64))
        bounds = [start + (size - start) * index // segment_count for index in range(segment_count)]
        bounds.append(size)
        args = [
            (
                str(self._source),
                bounds[index],
                bounds[index + 1],
                self._start_token,
                self._end_token,
                ancestors,
                self._target,
                self._block,
            )
            for index in range(segment_count)
        ]
        context = multiprocessing.get_context("spawn")
        pool = context.Pool(processes=min(workers, len(args)))
        completed = False
        try:
            results = pool.starmap(_scan_segment, args)
            completed = True
        finally:
            if completed:
                pool.close()
            else:
                pool.terminate()
            pool.join()
        if any(result.fallback for result in results):
            raise _FallbackError
        raw_chunks = [chunk for result in results for chunk in result.chunks]
        if not raw_chunks:
            raise _FallbackError
        raw_chunks.sort(key=lambda chunk: chunk.byte_start)
        previous_end = first_record_start
        for chunk in raw_chunks:
            if chunk.byte_start < previous_end:
                raise _FallbackError
            if chunk.byte_start > previous_end and not _gap_is_whitespace(
                self._source, previous_end, chunk.byte_start
            ):
                raise _FallbackError
            previous_end = chunk.byte_end
        merged: list[Chunk] = []
        next_index = 0
        for chunk in raw_chunks:
            merged.append(
                Chunk(
                    len(merged),
                    chunk.byte_start,
                    chunk.byte_end,
                    chunk.record_count,
                    next_index,
                    ancestors,
                    "utf-8",
                )
            )
            next_index += chunk.record_count
        self._validate_tail(merged[-1].byte_end, ancestors)
        return merged

    def _validate_tail(self, last_end: int, ancestors: tuple[Ancestor, ...]) -> None:
        tail_pattern = re.compile(rb"<" + re.escape(self._leaf) + rb"(?=[\s/>])")
        with self._source.open("rb") as handle:
            handle.seek(last_end)
            overlap = b""
            while True:
                block = handle.read(self._block)
                if not block:
                    break
                data = overlap + block
                if tail_pattern.search(data):
                    raise _FallbackError
                overlap = data[-(len(self._leaf) + 2) :]
        parser = expat.ParserCreate()
        try:
            with _TailReader(self._source, last_end, ancestors) as stream:
                while True:
                    block = stream.read(1024 * 1024)
                    if not block:
                        break
                    parser.Parse(block, False)
                parser.Parse(b"", True)
        except expat.ExpatError as exc:
            raise etree.XMLSyntaxError(
                str(exc), 0, getattr(exc, "lineno", 0), getattr(exc, "offset", 0)
            ) from exc


class _GeneralScanner:
    """Scanner for namespaces, comments, CDATA, PIs and nested same-name records."""

    def __init__(self, source: Path, config: ExtractionConfig, workers: int) -> None:
        self._source = source
        self._spec = config.record_spec
        self._chain = self._spec.chain
        self._anchored = self._spec.anchored
        leaf = self._spec.leaf_tag
        self._leaf_clark = leaf
        self._local = leaf.split("}", 1)[1] if leaf.startswith("{") else leaf
        self._encoding, self._bom_len = self._detect_encoding()
        self._local_bytes = self._local.encode(self._encoding)
        self._pattern = re.compile(
            rb"<!--|<!\[CDATA\[|<\?|<!|</?(?:[^\s/>:]+:)?"
            + re.escape(self._local_bytes)
            + rb"(?=[\s/>])(?:[^>\"']|\"[^\"]*\"|'[^']*')*>",
            re.S,
        )
        self._chain_locals = {
            segment.split("}", 1)[1] if segment.startswith("{") else segment
            for segment in self._chain
        }
        self._chain_locals_bytes = {
            segment.encode(self._encoding) for segment in self._chain_locals
        }
        self._ns: dict[str, str] = {}
        self._stack: list[
            tuple[
                bytes, str | None, list[tuple[str, str | None]], list[tuple[str, str | None]], bytes
            ]
        ] = []
        self._records = 0
        self._chunks: list[Chunk] = []
        self._current: dict[str, object] | None = None
        size = source.stat().st_size
        self._target = max(256 * 1024, size // max(1, min(workers * 2, 32)))
        self._inside = False
        self._nesting = 0
        self._root_seen = False
        self._root_closed = False
        self._rec_start = 0
        self._rec_ctx_key: tuple[object, ...] = ()
        self._rec_ctx_snapshot: tuple[Ancestor, ...] = ()
        self._dirty = True
        self._can_match = False
        self._ctx_key: tuple[object, ...] = ()
        self._ctx_snapshot: tuple[Ancestor, ...] = ()
        self._base = 0
        self._mstart = 0
        self._mend = 0

    def _detect_encoding(self) -> tuple[str, int]:
        with self._source.open("rb") as handle:
            head = handle.read(4096)
        if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
            raise ConfigError("--workers >1 does not support UTF-16/UTF-32 input")
        bom_len = 3 if head.startswith(b"\xef\xbb\xbf") else 0
        match = _XML_DECL_RE.search(head)
        if match:
            declared = match.group(1).decode("ascii", "replace").strip().lower()
            encoding = _SUPPORTED_ENCODINGS.get(declared)
            if encoding is None:
                raise ConfigError(
                    f"--workers >1 does not support encoding {declared!r}; use --workers 1"
                )
            return encoding, bom_len
        return "utf-8", bom_len

    def _apply_decls(self, decls: list[tuple[str, str]]) -> list[tuple[str, str | None]]:
        previous: list[tuple[str, str | None]] = []
        for prefix, uri in decls:
            previous.append((prefix, self._ns.get(prefix)))
            self._ns[prefix] = uri
        return previous

    def _restore(self, previous: list[tuple[str, str | None]]) -> None:
        for prefix, old in reversed(previous):
            if old is None:
                self._ns.pop(prefix, None)
            else:
                self._ns[prefix] = old

    def _resolve(self, raw: bytes) -> str:
        name = raw.decode(self._encoding)
        if ":" in name:
            prefix, local = name.split(":", 1)
            uri = self._ns.get(prefix)
            if uri is None:
                raise ValueError(f"unbound namespace prefix {prefix!r}")
            return f"{{{uri}}}{local}" if uri else local
        uri = self._ns.get("")
        return f"{{{uri}}}{name}" if uri else name

    def _parse_start(self, tag: bytes) -> tuple[bytes, list[tuple[str, str]], bool]:
        inner = tag[1:-1]
        self_closing = inner.endswith(b"/")
        if self_closing:
            inner = inner[:-1]
        raw = inner.split(None, 1)[0] if inner else b""
        decls: list[tuple[str, str]] = []
        if b"xmlns" in inner:
            for match in _ATTR_RE.finditer(inner):
                name = match.group(1)
                if name == b"xmlns":
                    prefix = ""
                elif name.startswith(b"xmlns:"):
                    prefix = name[6:].decode(self._encoding)
                else:
                    continue
                value = match.group(2) if match.group(2) is not None else match.group(3)
                decls.append((prefix, _unescape(value.decode(self._encoding))))
        return raw, decls, self_closing

    def _refresh_ctx(self) -> None:
        if not self._dirty:
            return
        stack = self._stack
        chain = self._chain
        if self._anchored:
            self._can_match = len(stack) + 1 == len(chain) and all(
                frame[1] == tag for frame, tag in zip(stack, chain[:-1], strict=False)
            )
        else:
            count = len(chain) - 1
            tail = stack[len(stack) - count :] if count else []
            self._can_match = len(stack) >= count and all(
                frame[1] == tag for frame, tag in zip(tail, chain[:-1], strict=False)
            )
        self._ctx_key = tuple((frame[0], frame[4], tuple(sorted(frame[2]))) for frame in stack)
        self._ctx_snapshot = tuple(
            Ancestor(frame[0].decode(self._encoding), frame[4]) for frame in stack
        )
        self._dirty = False

    def _push(
        self,
        raw: bytes,
        clark: str | None,
        decls: list[tuple[str, str]],
        previous: list[tuple[str, str | None]],
        start_tag: bytes,
    ) -> None:
        self._stack.append((raw, clark, decls, previous, start_tag))
        self._dirty = True

    def _pop(self, raw: bytes) -> None:
        if not self._stack:
            raise ValueError(f"unexpected end tag {raw!r}")
        top_raw, _clark, _decls, previous, _tag = self._stack.pop()
        if top_raw != raw:
            raise ValueError(f"mismatched end tag {raw!r}, expected {top_raw!r}")
        self._restore(previous)
        if not self._stack:
            self._root_closed = True
        self._dirty = True

    def _process_start(self, tag: bytes) -> None:
        raw, decls, self_closing = self._parse_start(tag)
        previous = self._apply_decls(decls)
        try:
            local = raw.split(b":", 1)[-1]
            clark = self._resolve(raw) if local in self._chain_locals_bytes else None
        except Exception:
            self._restore(previous)
            raise
        if not self._stack:
            if self._root_closed:
                self._restore(previous)
                raise ValueError("multiple root elements")
            self._root_seen = True
        if clark is not None and not self._inside:
            self._refresh_ctx()
            if self._can_match and clark == self._leaf_clark:
                self._restore(previous)
                self._rec_start = self._base + self._mstart
                self._rec_ctx_key = self._ctx_key
                self._rec_ctx_snapshot = self._ctx_snapshot
                if self_closing:
                    self._finish_record(self._base + self._mend)
                else:
                    self._inside = True
                    self._nesting = 1
                return
        if self_closing:
            self._restore(previous)
            if not self._stack:
                self._root_closed = True
        else:
            self._push(raw, clark, decls, previous, tag)

    def _process_end(self, tag: bytes) -> None:
        raw = tag[2:-1].strip()
        self._pop(raw)

    def _process_gap(self, gap: bytes) -> None:
        if not gap:
            return
        last_end = 0
        for match in _TAG_RE.finditer(gap):
            text = gap[last_end : match.start()]
            if text.strip() and not self._stack:
                raise ValueError("text before or after the root element")
            last_end = match.end()
            tag = bytes(match.group(0))
            if tag.startswith(b"</"):
                self._process_end(tag)
            elif tag.startswith(b"<?"):
                continue
            elif tag.startswith(b"<!"):
                raise ValueError("DTD/entity markup not supported")
            else:
                self._process_start(tag)
        tail = gap[last_end:]
        if tail.strip() and not self._stack:
            raise ValueError("text before or after the root element")
        if b"<" in tail:
            raise ValueError("malformed markup in gap")

    def _finish_record(self, end: int) -> None:
        self._records += 1
        start = self._rec_start
        ctx_key = self._rec_ctx_key
        ctx_snapshot = self._rec_ctx_snapshot
        if not ctx_snapshot:
            raise ValueError("parallel extraction requires records nested inside a root element")
        current = self._current
        if current is None:
            self._current = {
                "byte_start": start,
                "byte_end": end,
                "record_count": 1,
                "start_index": self._records - 1,
                "ctx_key": ctx_key,
                "ancestors": ctx_snapshot,
            }
        elif current["ctx_key"] != ctx_key or end - int(current["byte_start"]) >= self._target:
            self._emit_chunk()
            self._current = {
                "byte_start": start,
                "byte_end": end,
                "record_count": 1,
                "start_index": self._records - 1,
                "ctx_key": ctx_key,
                "ancestors": ctx_snapshot,
            }
        else:
            current["byte_end"] = end
            current["record_count"] = int(current["record_count"]) + 1
        self._inside = False
        self._nesting = 0

    def _emit_chunk(self) -> None:
        current = self._current
        if current is None:
            return
        self._chunks.append(
            Chunk(
                len(self._chunks),
                int(current["byte_start"]),
                int(current["byte_end"]),
                int(current["record_count"]),
                int(current["start_index"]),
                current["ancestors"],  # type: ignore[arg-type]
                self._encoding,
            )
        )
        self._current = None

    def _skip_until(
        self, handle: IO[bytes], buf: bytes, base: int, closing: bytes
    ) -> tuple[bytes, int]:
        index = buf.find(closing)
        if index != -1:
            after = index + len(closing)
            return buf[after:], base + after
        keep = len(closing) - 1
        overlap = buf[-keep:] if keep and len(buf) >= keep else buf
        offset = base + len(buf)
        while True:
            block = handle.read(self._block)
            if not block:
                raise ValueError(f"unterminated {closing!r}")
            data = overlap + block
            index = data.find(closing)
            if index != -1:
                after = index + len(closing)
                return data[after:], offset - len(overlap) + after
            offset += len(block)
            overlap = data[-keep:] if keep else b""

    _block = 4 * 1024 * 1024

    def scan(self) -> list[Chunk]:
        with self._source.open("rb") as handle:
            buf = b""
            base = 0
            pos = self._bom_len
            eof = False
            while True:
                if not eof and len(buf) - pos < self._block // 2:
                    if pos > 0:
                        buf = buf[pos:]
                        base += pos
                        pos = 0
                    block = handle.read(self._block)
                    if block:
                        buf += block
                    else:
                        eof = True
                restarted = False
                for match in self._pattern.finditer(buf, pos):
                    token = match.group(0)
                    if token == b"<!" and not eof and len(buf) - match.start() < 9:
                        if pos > 0:
                            buf = buf[pos:]
                            base += pos
                            pos = 0
                        block = handle.read(self._block)
                        if block:
                            buf += block
                        else:
                            eof = True
                        restarted = True
                        break
                    self._base = base
                    self._mstart = match.start()
                    self._mend = match.end()
                    if not self._inside:
                        self._process_gap(buf[pos : match.start()])
                    if token == b"<!--":
                        buf, base = self._skip_until(
                            handle, buf[match.end() :], base + match.end(), b"-->"
                        )
                        pos = 0
                        restarted = True
                        break
                    if token == b"<![CDATA[":
                        buf, base = self._skip_until(
                            handle, buf[match.end() :], base + match.end(), b"]]>"
                        )
                        pos = 0
                        restarted = True
                        break
                    if token == b"<?":
                        buf, base = self._skip_until(
                            handle, buf[match.end() :], base + match.end(), b"?>"
                        )
                        pos = 0
                        restarted = True
                        break
                    if token == b"<!":
                        raise ValueError("DTD/entity markup not supported")
                    is_end = token.startswith(b"</")
                    if self._inside:
                        if is_end:
                            self._nesting -= 1
                            if self._nesting == 0:
                                self._finish_record(base + match.end())
                        else:
                            inner = token[1:-1]
                            if not inner.endswith(b"/"):
                                self._nesting += 1
                    elif is_end:
                        self._process_end(token)
                    else:
                        self._process_start(token)
                    pos = match.end()
                    if pos > self._block:
                        buf = buf[pos:]
                        base += pos
                        pos = 0
                        restarted = True
                        break
                if restarted:
                    continue
                seg = buf[pos:]
                if self._inside:
                    tail = seg.rfind(b"<")
                    new_pos = len(buf) if tail == -1 else pos + tail
                else:
                    last_end = 0
                    for tag_match in _TAG_RE.finditer(seg):
                        last_end = tag_match.end()
                    if last_end:
                        self._process_gap(seg[:last_end])
                    tail = seg[last_end:]
                    if b"<" in tail:
                        new_pos = pos + last_end + tail.find(b"<")
                    else:
                        if tail.strip() and not self._stack:
                            raise ValueError("text before or after the root element")
                        new_pos = len(buf)
                if eof:
                    if buf[new_pos:].strip():
                        raise ValueError("malformed XML at end of file")
                    break
                pos = new_pos
            if self._inside:
                raise ValueError("unterminated record")
            if self._stack:
                raise ValueError("unclosed element at end of file")
            self._emit_chunk()
        return self._chunks


def _unescape(value: str) -> str:
    if "&" not in value:
        return value
    return (
        value.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )


def scan_chunks(source: Path, config: ExtractionConfig, workers: int) -> list[Chunk]:
    """Split ``source`` at record boundaries, using the fast path when provably safe."""
    try:
        scanner = _FastScanner(source, config, workers)
        if workers > 1 and source.stat().st_size >= 4 * 1024 * 1024:
            return scanner.scan_parallel(workers)
        return scanner.scan()
    except _FallbackError:
        pass
    try:
        return _GeneralScanner(source, config, workers).scan()
    except ConfigError:
        raise
    except ValueError as exc:
        message = str(exc)
        if "DTD/entity" in message or "requires records nested" in message:
            raise ConfigError(f"parallel scan failed: {message}") from exc
        raise etree.XMLSyntaxError(f"parallel scan failed: {message}", 0, 0, 0) from exc


class _TailReader:
    """File-like stream of ancestor start tags followed by the file tail."""

    def __init__(self, source: Path, start: int, ancestors: tuple[Ancestor, ...]) -> None:
        self._handle = source.open("rb")
        self._handle.seek(start)
        self._prefix = b"".join(ancestor.start_tag for ancestor in ancestors)
        self._prefix_pos = 0

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        parts: list[bytes] = []
        if self._prefix_pos < len(self._prefix):
            take = self._prefix[self._prefix_pos :]
            if size > 0:
                take = take[:size]
            self._prefix_pos += len(take)
            parts.append(take)
            if size > 0:
                size -= len(take)
        if size != 0:
            block = self._handle.read(size if size > 0 else -1)
            if block:
                parts.append(block)
        return b"".join(parts)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> _TailReader:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self.close()
        return False


class _ChunkReader:
    """File-like synthetic XML stream: ancestors + chunk bytes + closing tags."""

    def __init__(self, source: Path, chunk: Chunk) -> None:
        self._handle = source.open("rb")
        self._handle.seek(chunk.byte_start)
        self._remaining = chunk.byte_end - chunk.byte_start
        self._prefix = self._make_prefix(chunk)
        self._suffix = b"".join(
            b"</" + ancestor.raw_name.encode(chunk.encoding) + b">"
            for ancestor in reversed(chunk.ancestors)
        )
        self._prefix_pos = 0
        self._suffix_pos = 0

    @staticmethod
    def _make_prefix(chunk: Chunk) -> bytes:
        declaration = b""
        if chunk.encoding != "utf-8":
            declaration = (
                b'<?xml version="1.0" encoding="' + chunk.encoding.encode("ascii") + b'"?>'
            )
        return declaration + b"".join(ancestor.start_tag for ancestor in chunk.ancestors)

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        if size < 0:
            size = len(self._prefix) + self._remaining + len(self._suffix)
        parts: list[bytes] = []
        need = size
        if self._prefix_pos < len(self._prefix) and need > 0:
            take = self._prefix[self._prefix_pos : self._prefix_pos + need]
            self._prefix_pos += len(take)
            parts.append(take)
            need -= len(take)
        if need > 0 and self._remaining > 0:
            data = self._handle.read(min(need, self._remaining))
            if not data:
                raise OSError("unexpected end of source while reading a chunk")
            self._remaining -= len(data)
            parts.append(data)
            need -= len(data)
        if need > 0 and self._suffix_pos < len(self._suffix):
            take = self._suffix[self._suffix_pos : self._suffix_pos + need]
            self._suffix_pos += len(take)
            parts.append(take)
        return b"".join(parts)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> _ChunkReader:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        self.close()
        return False


def _error_payload(exc: BaseException) -> dict[str, object]:
    payload: dict[str, object] = {
        "type": type(exc).__name__,
        "message": str(exc),
    }
    if isinstance(exc, FieldTypeError):
        payload["field"] = exc.field
        payload["raw"] = exc.raw
    elif isinstance(exc, MissingRequiredFieldError):
        payload["field"] = exc.field
    elif isinstance(exc, etree.XMLSyntaxError):
        payload["line"] = getattr(exc, "lineno", 0) or 0
        payload["column"] = getattr(exc, "offset", 0) or 0
    return payload


def _error_from_payload(payload: dict[str, object]) -> BaseException:
    name = str(payload.get("type", "Exception"))
    message = str(payload.get("message", ""))
    if name == "FieldTypeError":
        return FieldTypeError(
            message, field=str(payload.get("field", "")), raw=str(payload.get("raw", ""))
        )
    if name == "MissingRequiredFieldError":
        return MissingRequiredFieldError(message, field=str(payload.get("field", "")))
    if name == "XMLSyntaxError":
        return etree.XMLSyntaxError(
            message, 0, int(payload.get("line", 0)), int(payload.get("column", 0)) + 1
        )
    for error_type in (RecordPathError, ConfigError, WriterError, CheckpointError, GigaXMLError):
        if name == error_type.__name__:
            return error_type(message)
    return RuntimeError(f"parallel worker failed with {name}: {message}")


def _shard_paths(shard_dir: Path, index: int, output_format: str) -> tuple[Path, Path]:
    extension = "pickle" if output_format == "parquet" else output_format
    return (
        shard_dir / f"chunk-{index:06d}.{extension}",
        shard_dir / f"chunk-{index:06d}.rejected.jsonl",
    )


def _run_chunk(
    source: str,
    chunk: Chunk,
    config: ExtractionConfig,
    output_format: str,
    batch_size: int,
    shard_dir: str,
) -> ChunkResult:
    """Worker entry point: parse one chunk, extract every field, write one shard."""
    shard, rejection_shard = _shard_paths(Path(shard_dir), chunk.index, output_format)
    rejections = RejectionLog(rejection_shard)
    writer: RowWriter | None = None
    pickle_handle: IO[bytes] | None = None
    local_index = 0
    try:
        with _ChunkReader(Path(source), chunk) as stream:
            reader = StreamingRecordReader(stream, config.record_path, config.namespaces or None)
            if output_format == "parquet":
                pickle_handle = shard.open("wb")
                pickler = pickle.Pickler(pickle_handle, protocol=pickle.HIGHEST_PROTOCOL)
            else:
                worker_batch = batch_size if output_format == "parquet" else min(batch_size, 1000)
                writer = create_writer(
                    shard,
                    config.fields,
                    batch_size=worker_batch,
                    output_format=output_format,
                    header=False,
                )
            with rejections:
                for record in reader:
                    local_index += 1
                    try:
                        values = extract_record(record, config.fields).values
                    except QUARANTINABLE as exc:
                        if config.on_error is not ErrorPolicy.QUARANTINE:
                            raise
                        rejections.reject(chunk.start_index + local_index, config.record_path, exc)
                        continue
                    if writer is not None:
                        writer.write(values)
                    else:
                        assert pickle_handle is not None
                        pickler.dump(values)
                        pickler.clear_memo()
                if writer is not None:
                    writer.close()
        if local_index != chunk.record_count:
            raise ConfigError(
                f"chunk {chunk.index} expected {chunk.record_count} records, parsed {local_index}"
            )
        rows = writer.rows_written if writer is not None else local_index - rejections.count
        return ChunkResult(chunk.index, rows, local_index, rejections.count)
    except Exception as exc:
        if writer is not None:
            writer.abandon()
        if pickle_handle is not None:
            pickle_handle.close()
        rows = writer.rows_written if writer is not None else 0
        return ChunkResult(chunk.index, rows, local_index, rejections.count, _error_payload(exc))


def iter_chunk_results(
    source: Path,
    chunks: Sequence[Chunk],
    config: ExtractionConfig,
    output_format: str,
    batch_size: int,
    workers: int,
    shard_dir: Path,
) -> Iterator[ChunkResult]:
    """Yield worker results in chunk order, terminating the pool on early exit."""
    if len(chunks) == 1:
        yield _run_chunk(str(source), chunks[0], config, output_format, batch_size, str(shard_dir))
        return
    context = multiprocessing.get_context("spawn")
    pool = context.Pool(processes=min(workers, len(chunks)))
    completed = False
    try:
        pending = [
            pool.apply_async(
                _run_chunk,
                args=(
                    str(source),
                    chunk,
                    config,
                    output_format,
                    batch_size,
                    str(shard_dir),
                ),
            )
            for chunk in chunks
        ]
        for result in pending:
            yield result.get()
        completed = True
    finally:
        if completed:
            pool.close()
        else:
            pool.terminate()
        pool.join()


def _write_csv_header(partial: Path, config: ExtractionConfig) -> None:
    buffer = io.StringIO()
    csv.writer(buffer).writerow(config.field_names)
    partial.write_bytes(buffer.getvalue().encode("utf-8"))


def _copy_shard(shard: Path, target: IO[bytes]) -> None:
    with shard.open("rb") as source:
        shutil.copyfileobj(source, target, length=1024 * 1024)


def _merge_parquet_shard(shard: Path, writer: RowWriter) -> None:
    with shard.open("rb") as handle:
        unpickler = pickle.Unpickler(handle)
        while True:
            try:
                writer.write(unpickler.load())
            except EOFError:
                break


def run_parallel_extract(
    args: object,
    config: ExtractionConfig,
    progress: ProgressReporter | None = None,
) -> ParallelOutcome:
    """Run the opt-in parallel path and return the merged outcome or failure."""
    source = Path(str(args.source))
    output = Path(str(args.output))
    requested = int(getattr(args, "workers", 1))
    workers = resolve_workers(requested)
    rejections = MergedRejections(output.parent / DEFAULT_REJECTION_FILENAME)
    writer: ParallelOutput | RowWriter | None = None
    total_records = 0
    total_rows = 0
    total_rejected = 0
    error: BaseException | None = None
    partial: Path | None = None
    # Keep the working shards beside the output so the final rename stays on one
    # filesystem; the output publication rule forbids reaching for tempfile here.
    shard_dir = output.with_name(f".{output.name}.shards-{uuid.uuid4().hex}")
    shard_dir.mkdir(mode=0o700)
    try:
        output_format = (
            str(args.format) if args.format is not None else WriterFormat.from_path(output).value
        )
        WriterFormat.from_name(output_format)
        batch_size = int(getattr(args, "batch_size", 5000))
        if batch_size < 1:
            raise WriterError(f"batch_size must be at least 1, got {batch_size!r}")
        if not config.fields:
            raise WriterError("a writer needs at least one field to write")
        chunks = scan_chunks(source, config, workers)
        if not chunks:
            raise RecordPathError(
                f"record_path {config.record_path!r} matched 0 elements in {source}"
            )
        expected_start = 0
        for chunk in chunks:
            if chunk.start_index != expected_start:
                raise ConfigError("parallel scan produced non-contiguous record indices")
            expected_start += chunk.record_count
        partial = output.with_name(output.name + PARTIAL_SUFFIX)
        if output_format == "parquet":
            writer = create_writer(
                output, config.fields, batch_size=batch_size, output_format="parquet"
            )
        else:
            try:
                if output_format == "csv":
                    _write_csv_header(partial, config)
                else:
                    partial.write_bytes(b"")
            except OSError as exc:
                raise WriterError(f"cannot open {str(partial)!r} for writing: {exc}") from exc
            writer = ParallelOutput(output, partial)
        for result in iter_chunk_results(
            source, chunks, config, output_format, batch_size, workers, shard_dir
        ):
            rejection_shard = _shard_paths(shard_dir, result.index, output_format)[1]
            rejections.append_shard(rejection_shard)
            total_rejected = rejections.count
            if result.error is not None:
                error = _error_from_payload(result.error)
                break
            if isinstance(writer, ParallelOutput):
                shard = _shard_paths(shard_dir, result.index, output_format)[0]
                with partial.open("ab") as target:
                    _copy_shard(shard, target)
                total_rows += result.rows
                writer.rows_written = total_rows
            else:
                assert writer is not None
                shard = _shard_paths(shard_dir, result.index, output_format)[0]
                _merge_parquet_shard(shard, writer)
                total_rows = writer.rows_written
            total_records += result.records
            if progress is not None:
                progress.tick(total_records, total_rows, total_rejected)
        if error is None:
            if isinstance(writer, ParallelOutput):
                try:
                    partial.replace(output)
                except OSError as exc:
                    raise WriterError(
                        f"could not move the finished output onto {str(output)!r}: {exc}"
                    ) from exc
                writer.published = True
            else:
                assert writer is not None
                writer.close()
            if progress is not None:
                progress.finish(total_records, total_rows, total_rejected)
        else:
            if isinstance(writer, ParallelOutput):
                writer.rows_written = total_rows
            else:
                assert writer is not None
                writer.abandon()
            if progress is not None:
                progress.finish(total_records, total_rows, total_rejected)
    except BaseException as exc:
        error = exc
        if isinstance(writer, ParallelOutput):
            writer.rows_written = total_rows
        elif writer is not None:
            writer.abandon()
        if progress is not None:
            progress.finish(total_records, total_rows, total_rejected)
    finally:
        if error is not None and partial is not None:
            with contextlib.suppress(OSError):
                partial.unlink()
        shutil.rmtree(shard_dir, ignore_errors=True)
    stats = RunStats(
        records_processed=total_records,
        rejected=total_rejected,
        rejected_path=None if rejections.written_path is None else str(rejections.written_path),
        limit_hit=False,
    )
    return ParallelOutcome(writer, rejections, stats, error)
