"""In-process coverage for the parallel scanner, worker and merge internals."""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from lxml import etree

from gigaxml import parallel
from gigaxml.config_shape import ExtractionConfig, parse_config
from gigaxml.errors import (
    CheckpointError,
    ConfigError,
    FieldTypeError,
    GigaXMLError,
    MissingRequiredFieldError,
    RecordPathError,
    WriterError,
)
from gigaxml.parallel import (
    Ancestor,
    Chunk,
    ChunkResult,
    MergedRejections,
    ParallelOutput,
    _ChunkReader,
    _error_from_payload,
    _error_payload,
    _FallbackError,
    _FastScanner,
    _gap_is_whitespace,
    _GeneralScanner,
    _has_unclosed_start,
    _next_start,
    _run_chunk,
    _scan_segment,
    _SegmentScan,
    _TailReader,
    _unescape,
    _Window,
    run_parallel_extract,
    scan_chunks,
    validate_parallel_request,
)
from gigaxml.record_path import RecordPathSpec


def make_config(
    record: str = "/root/item",
    fields: dict[str, object] | None = None,
    **extra: object,
) -> ExtractionConfig:
    payload: dict[str, object] = {
        "record": record,
        "fields": fields if fields is not None else {"id": {"path": "id"}},
    }
    payload.update(extra)
    return parse_config(payload)


def write_bytes(tmp_path: Path, data: bytes, name: str = "data.xml") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_parallel_output_and_merged_rejections_views(tmp_path: Path) -> None:
    output = ParallelOutput(tmp_path / "out.csv", tmp_path / "out.part", rows_written=3)
    assert output.rows_accepted == 3

    rejections = MergedRejections(tmp_path / "rejected.jsonl")
    shard = tmp_path / "shard.jsonl"
    shard.write_text("a\nb\n", encoding="utf-8")
    rejections.append_shard(shard)
    assert rejections.total == 2
    assert rejections.flush() is None
    assert rejections.close() is None
    with rejections as entered:
        assert entered is rejections
    assert rejections.__exit__(None, None, None) is False


def test_validate_parallel_request_rejects_zero_workers(tmp_path: Path) -> None:
    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    args = SimpleNamespace(source=str(source), workers=0)
    with pytest.raises(ConfigError, match="at least 1"):
        validate_parallel_request(args, make_config())


@pytest.mark.parametrize(
    ("block_size", "data"),
    [
        (4, b"aaa<" + b"!DOCTYPE"),
        (4, b"aaa<" + b"?pi"),
        (4, b"xmln" + b"s='urn:x'"),
    ],
)
def test_window_rejects_marker_split_across_blocks(block_size: int, data: bytes) -> None:
    window = _Window(io.BytesIO(data), 0, block_size)
    window.fill(block_size)
    with pytest.raises(_FallbackError):
        window.fill(block_size * 2)


def test_next_start_and_unclosed_start_edges() -> None:
    assert _next_start(b"<item", 0, b"<item", 5) == 0
    assert _next_start(b"<items<item ", 0, b"<item", 5) == 6
    assert _has_unclosed_start(b"<item", 0, b"<item", 5) is True
    assert _has_unclosed_start(b"<items<item ", 0, b"<item", 5) is True
    assert _has_unclosed_start(b"<items ", 0, b"<item", 5) is False


def test_gap_is_whitespace_edges(tmp_path: Path) -> None:
    source = tmp_path / "gap.txt"
    source.write_bytes(b"   \n x")
    assert _gap_is_whitespace(source, 3, 3) is True
    assert _gap_is_whitespace(source, 0, 4) is True
    assert _gap_is_whitespace(source, 0, 6) is False
    assert _gap_is_whitespace(source, 6, 10) is False


@pytest.mark.parametrize("target", [1, 1_000_000])
def test_scan_segment_collects_chunks_with_small_blocks(tmp_path: Path, target: int) -> None:
    records = b"".join(f"<item><id>{index}</id></item>".encode() for index in range(5))
    data = b"<root><products>" + records + b"</products></root>"
    source = write_bytes(tmp_path, data)
    ancestors = (Ancestor("root", b"<root>"), Ancestor("products", b"<products>"))
    seg_start = data.index(b"<item")
    seg_end = data.index(b"</products>")
    result = _scan_segment(
        str(source), seg_start, seg_end, b"<item", b"</item>", ancestors, target, 16
    )
    assert not result.fallback
    assert sum(chunk.record_count for chunk in result.chunks) == 5
    assert result.chunks[0].byte_start == seg_start
    assert result.chunks[-1].byte_end == seg_end


def test_scan_segment_empty_and_leading_gap(tmp_path: Path) -> None:
    empty = write_bytes(tmp_path, b"<root><products></products></root>", "empty.xml")
    ancestors = (Ancestor("root", b"<root>"), Ancestor("products", b"<products>"))
    result = _scan_segment(
        str(empty), 0, empty.stat().st_size, b"<item", b"</item>", ancestors, 10, 16
    )
    assert result.chunks == []
    assert not result.fallback

    data = b"<root><products>" + b" " * 40 + b"<item>a</item></products></root>"
    source = write_bytes(tmp_path, data, "gap.xml")
    result = _scan_segment(str(source), 0, len(data), b"<item", b"</item>", ancestors, 10, 8)
    assert not result.fallback
    assert sum(chunk.record_count for chunk in result.chunks) == 1


@pytest.mark.parametrize(
    "data",
    [
        b'<root><item attr="x></item></root>',
        b"<root><item/></item></root>",
        b"<root><item><item></item></root>",
        b"<root><item>a</item>junk<item>b</item></root>",
        b"<root><item ",
        b"<root><item",
        b"<root><item>a",
        b"<root><item>a</item><item",
        b"<root><item>a</item><!-- comment --><item>b</item></root>",
    ],
)
def test_scan_segment_rejects_malformed_or_special_input(tmp_path: Path, data: bytes) -> None:
    source = write_bytes(tmp_path, data)
    ancestors = (Ancestor("root", b"<root>"),)
    result = _scan_segment(str(source), 0, len(data), b"<item", b"</item>", ancestors, 10, 8)
    assert result.fallback


def test_fast_scanner_rejects_clark_leaf_and_unclosed_xml_decl(tmp_path: Path) -> None:
    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    config = make_config()
    clark_config = replace(
        config, record_spec=RecordPathSpec(("root", "{urn:x}item"), anchored=True)
    )
    with pytest.raises(_FallbackError):
        _FastScanner(source, clark_config, 2)

    decl_source = write_bytes(tmp_path, b'<?xml version="1.0"', "decl.xml")
    scanner = _FastScanner(decl_source, config, 2)
    with pytest.raises(_FallbackError):
        scanner._start_offset()


@pytest.mark.parametrize(
    "prefix",
    [
        b"x" * (4 * 1024 * 1024 + 1),
        b"junk<root>",
        b"<root></other>",
        b"<?pi?><root>",
        b"<root/>",
        b"<>",
        b"<root>junk",
    ],
)
def test_fast_scanner_parse_prefix_edges(tmp_path: Path, prefix: bytes) -> None:
    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    config = make_config("/root/products/item")
    scanner = _FastScanner(source, config, 2)
    with pytest.raises(_FallbackError):
        scanner._parse_prefix(prefix)


def test_fast_scanner_parse_prefix_and_boundary_ok(tmp_path: Path) -> None:
    source = write_bytes(tmp_path, b"<root><products><item><id>1</id></item></products></root>")
    config = make_config("/root/products/item")
    scanner = _FastScanner(source, config, 2)
    ancestors = scanner._parse_prefix(b"<root><products>")
    assert [ancestor.raw_name for ancestor in ancestors] == ["root", "products"]
    assert _FastScanner._boundary_ok(b"<item ", 5) is True
    assert _FastScanner._boundary_ok(b"<item>", 5) is True
    assert _FastScanner._boundary_ok(b"<item/", 5) is True
    assert _FastScanner._boundary_ok(b"<itemx", 5) is False
    assert _FastScanner._boundary_ok(b"<item", 5) is False


@pytest.mark.parametrize(
    "data",
    [
        b"<root><products></item></products></root>",
        b"<root><products><itemx></item></products></root>",
        b"<root><products><item>a</item>junk<item>b</item></products></root>",
        b"<root><products><item</item></products></root>",
        b"<root><products><item </item></products></root>",
        b'<root><products><item a="x></item></products></root>',
        b"<root><products><item/></item></products></root>",
    ],
)
def test_fast_scanner_scan_rejects_malformed_shapes(tmp_path: Path, data: bytes) -> None:
    source = write_bytes(tmp_path, data)
    scanner = _FastScanner(source, make_config("/root/products/item"), 2)
    with pytest.raises(_FallbackError):
        scanner.scan()


def test_fast_scanner_scan_small_block_covers_boundaries(tmp_path: Path) -> None:
    data = b"<root><products><item>abcdefghij</item><item>klmnopqrst</item></products></root>"
    source = write_bytes(tmp_path, data)
    scanner = _FastScanner(source, make_config("/root/products/item"), 2)
    scanner._block = 32
    chunks = scanner.scan()
    assert sum(chunk.record_count for chunk in chunks) == 2


def test_fast_scanner_validate_tail_direct(tmp_path: Path) -> None:
    ancestors = (Ancestor("root", b"<root>"), Ancestor("products", b"<products>"))
    bad_tail = write_bytes(
        tmp_path, b"<root><products><item>a</item></products><item/>", "tail.xml"
    )
    data = bad_tail.read_bytes()
    last_end = data.index(b"</item>") + len(b"</item>")
    scanner = _FastScanner(bad_tail, make_config("/root/products/item"), 2)
    with pytest.raises(_FallbackError):
        scanner._validate_tail(last_end, ancestors)

    malformed = write_bytes(tmp_path, b"<root><products><item>a</item></products>", "malformed.xml")
    scanner = _FastScanner(malformed, make_config("/root/products/item"), 2)
    with pytest.raises(etree.XMLSyntaxError):
        scanner._validate_tail(last_end, ancestors)


def test_tail_reader_and_chunk_reader_streams(tmp_path: Path) -> None:
    data = b"<root><products><item><id>1</id></item></products></root>"
    source = write_bytes(tmp_path, data)
    ancestors = (Ancestor("root", b"<root>"), Ancestor("products", b"<products>"))
    last_end = data.index(b"</item>") + len(b"</item>")

    tail = _TailReader(source, last_end, ancestors)
    assert tail.read(0) == b""
    assert tail.readable() is True
    assert tail.seekable() is False
    assert tail.read() == b"<root><products></products></root>"
    tail.close()

    with _TailReader(source, last_end, ancestors) as entered:
        assert entered.read(0) == b""

    chunk_start = data.index(b"<item")
    chunk_end = last_end
    chunk = Chunk(0, chunk_start, chunk_end, 1, 0, ancestors, "utf-8")
    reader = _ChunkReader(source, chunk)
    assert reader.read(0) == b""
    assert reader.readable() is True
    assert reader.seekable() is False
    assert reader.read() == b"<root><products><item><id>1</id></item></products></root>"
    reader.close()

    oversized = Chunk(0, chunk_start, len(data) + 10, 1, 0, ancestors, "utf-8")
    with _ChunkReader(source, oversized) as broken:
        assert broken.read()
        with pytest.raises(OSError, match="unexpected end of source"):
            broken.read()


class _FakePool:
    def __init__(
        self,
        results: list[_SegmentScan] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.results = results or []
        self.error = error
        self.closed = False
        self.terminated = False
        self.joined = False

    def starmap(self, _func: object, _args: list[object]) -> list[_SegmentScan]:
        if self.error is not None:
            raise self.error
        return self.results

    def close(self) -> None:
        self.closed = True

    def terminate(self) -> None:
        self.terminated = True

    def join(self) -> None:
        self.joined = True


def _patch_pool(monkeypatch: pytest.MonkeyPatch, pool: _FakePool) -> None:
    def make_pool(**_kwargs: object) -> _FakePool:
        return pool

    context = SimpleNamespace(Pool=make_pool)
    monkeypatch.setattr(
        parallel,
        "multiprocessing",
        SimpleNamespace(get_context=lambda _name: context),
    )


def test_fast_scanner_scan_parallel_merges_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"<root><products><item>a</item>  <item>b</item></products></root>"
    source = write_bytes(tmp_path, data)
    scanner = _FastScanner(source, make_config("/root/products/item"), 2)
    first_start = data.index(b"<item")
    first_end = data.index(b"</item>") + len(b"</item>")
    second_start = data.index(b"<item", first_end)
    second_end = data.index(b"</item>", second_start) + len(b"</item>")
    chunks = [
        Chunk(0, first_start, first_end, 1, 0, (), "utf-8"),
        Chunk(0, second_start, second_end, 1, 1, (), "utf-8"),
    ]
    pool = _FakePool([_SegmentScan(chunks)])
    _patch_pool(monkeypatch, pool)
    merged = scanner.scan_parallel(2)
    assert pool.closed is True
    assert pool.joined is True
    assert [chunk.start_index for chunk in merged] == [0, 1]
    assert merged[0].ancestors == (
        Ancestor("root", b"<root>"),
        Ancestor("products", b"<products>"),
    )


def test_fast_scanner_scan_parallel_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"<root><products><item>a</item>X<item>b</item></products></root>"
    source = write_bytes(tmp_path, data)
    scanner = _FastScanner(source, make_config("/root/products/item"), 2)
    first_start = data.index(b"<item")
    first_end = data.index(b"</item>") + len(b"</item>")
    second_start = data.index(b"<item", first_end)
    second_end = data.index(b"</item>", second_start) + len(b"</item>")

    pool = _FakePool([_SegmentScan([], True)])
    _patch_pool(monkeypatch, pool)
    with pytest.raises(_FallbackError):
        scanner.scan_parallel(2)

    pool = _FakePool([_SegmentScan([])])
    _patch_pool(monkeypatch, pool)
    with pytest.raises(_FallbackError):
        scanner.scan_parallel(2)

    overlapping = [
        Chunk(0, first_start, first_end, 1, 0, (), "utf-8"),
        Chunk(0, first_end - 1, second_end, 1, 1, (), "utf-8"),
    ]
    pool = _FakePool([_SegmentScan(overlapping)])
    _patch_pool(monkeypatch, pool)
    with pytest.raises(_FallbackError):
        scanner.scan_parallel(2)

    gapped = [
        Chunk(0, first_start, first_end, 1, 0, (), "utf-8"),
        Chunk(0, second_start, second_end, 1, 1, (), "utf-8"),
    ]
    pool = _FakePool([_SegmentScan(gapped)])
    _patch_pool(monkeypatch, pool)
    with pytest.raises(_FallbackError):
        scanner.scan_parallel(2)

    pool = _FakePool(error=RuntimeError("worker failed"))
    _patch_pool(monkeypatch, pool)
    with pytest.raises(RuntimeError, match="worker failed"):
        scanner.scan_parallel(2)
    assert pool.terminated is True
    assert pool.joined is True


def test_general_scanner_encoding_and_namespace_edges(tmp_path: Path) -> None:
    config = make_config()
    utf16 = write_bytes(tmp_path, b"\xff\xfe<\x00r\x00/\x00>\x00", "utf16.xml")
    with pytest.raises(ConfigError, match="UTF-16"):
        _GeneralScanner(utf16, config, 2).scan()

    unsupported = write_bytes(
        tmp_path,
        b'<?xml version="1.0" encoding="shift_jis"?><root><item><id>1</id></item></root>',
        "shift.xml",
    )
    with pytest.raises(ConfigError, match="encoding"):
        scan_chunks(unsupported, config, 2)

    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    scanner = _GeneralScanner(source, config, 2)
    scanner._ns = {"p": "urn:old"}
    previous = scanner._apply_decls([("p", "urn:new")])
    scanner._restore(previous)
    assert scanner._ns == {"p": "urn:old"}

    unbound = write_bytes(tmp_path, b"<root><!-- c --><p:item>a</p:item></root>", "unbound.xml")
    with pytest.raises(etree.XMLSyntaxError):
        scan_chunks(unbound, config, 2)

    non_anchored = write_bytes(
        tmp_path,
        b"<wrapper><!-- c --><products><item><id>1</id></item></products></wrapper>",
        "relative.xml",
    )
    chunks = scan_chunks(non_anchored, make_config("//products/item"), 2)
    assert sum(chunk.record_count for chunk in chunks) == 1


def test_general_scanner_self_closing_and_record_shapes(tmp_path: Path) -> None:
    config = make_config("/root/item")
    self_closing_child = write_bytes(
        tmp_path,
        b"<root><!-- c --><empty/><item><id>1</id></item></root>",
        "self_child.xml",
    )
    chunks = scan_chunks(self_closing_child, config, 2)
    assert sum(chunk.record_count for chunk in chunks) == 1

    self_closing_record = write_bytes(
        tmp_path, b"<root><!-- c --><item/></root>", "self_record.xml"
    )
    chunks = scan_chunks(self_closing_record, config, 2)
    assert sum(chunk.record_count for chunk in chunks) == 1

    no_records = write_bytes(tmp_path, b"<root><!-- c --></root>", "no_records.xml")
    assert _GeneralScanner(no_records, config, 2).scan() == []

    root_only = write_bytes(tmp_path, b"<!-- c --><root/>", "root_only.xml")
    assert _GeneralScanner(root_only, config, 2).scan() == []

    nested_record = write_bytes(tmp_path, b"<!-- c --><item>a</item>", "flat.xml")
    with pytest.raises(ConfigError, match="requires records nested"):
        scan_chunks(nested_record, make_config("/item"), 2)


def test_general_scanner_malformed_and_gap_errors(tmp_path: Path) -> None:
    config = make_config("/root/item")
    cases = [
        (b"<root><!-- c --></other></root>", ValueError),
        (b"</root><!-- c -->", ValueError),
        (b"<root><!-- c --></root><root/>", ValueError),
        (b"<root><!-- c --><item>a", ValueError),
        (b"<root><!-- c -->", ValueError),
        (b"<root><!-- c --></root>junk", ValueError),
        (b"<root><!-- c --></item></root>", ValueError),
    ]
    for index, (data, error_type) in enumerate(cases):
        source = write_bytes(tmp_path, data, f"bad-{index}.xml")
        with pytest.raises(error_type):
            _GeneralScanner(source, config, 2).scan()

    gap_source = write_bytes(tmp_path, b"<root/>", "gap-src.xml")

    def fresh_scanner() -> _GeneralScanner:
        return _GeneralScanner(gap_source, config, 2)

    with pytest.raises(ValueError, match="text before or after"):
        fresh_scanner()._process_gap(b"junk<root>")
    with pytest.raises(ValueError, match="text before or after"):
        fresh_scanner()._process_gap(b"<root></root>junk")
    with pytest.raises(ValueError, match="malformed markup"):
        fresh_scanner()._process_gap(b"<root><")
    with pytest.raises(ValueError, match="DTD/entity"):
        fresh_scanner()._process_gap(b"<!DOCTYPE root>")
    fresh_scanner()._process_gap(b"<?pi?><root></root>")


def test_general_scanner_skip_until(tmp_path: Path) -> None:
    config = make_config("/root/item")
    source = write_bytes(
        tmp_path,
        b"<root><item><id>1</id></item><!-- comment --></root>",
        "skip-until.xml",
    )
    scanner = _GeneralScanner(source, config, 2)
    scanner._block = 4
    result = scanner._skip_until(io.BytesIO(b"def-->rest"), b"abc", 0, b"-->")
    assert result == (b"re", 9)
    with pytest.raises(ValueError, match="unterminated"):
        scanner._skip_until(io.BytesIO(b"abc"), b"x", 0, b"-->")


def test_general_scanner_unescape() -> None:
    assert _unescape("a&amp;b&lt;c&gt;d&quot;e&apos;f") == "a&b<c>d\"e'f"


def test_error_payload_roundtrips_supported_errors() -> None:
    errors: list[BaseException] = [
        FieldTypeError("bad number", field="price", raw="abc"),
        MissingRequiredFieldError("missing id", field="id"),
        etree.XMLSyntaxError("bad xml", 0, 3, 5),
        RecordPathError("bad record"),
        ConfigError("bad config"),
        WriterError("bad writer"),
        CheckpointError("bad checkpoint"),
        GigaXMLError("base error"),
    ]
    for error in errors:
        payload = _error_payload(error)
        assert payload["type"] == type(error).__name__
        assert payload["message"] == str(error)
        restored = _error_from_payload(payload)
        assert type(restored) is type(error)
        if isinstance(error, FieldTypeError):
            assert isinstance(restored, FieldTypeError)
            assert restored.field == "price"
            assert restored.raw == "abc"
        if isinstance(error, MissingRequiredFieldError):
            assert isinstance(restored, MissingRequiredFieldError)
            assert restored.field == "id"

    unknown = _error_from_payload({"type": "Boom", "message": "oops"})
    assert isinstance(unknown, RuntimeError)
    assert "Boom" in str(unknown)


def _chunk_for(data: bytes, record_count: int = 3) -> Chunk:
    start = data.index(b"<item")
    end = data.index(b"</root>")
    return Chunk(0, start, end, record_count, 0, (Ancestor("root", b"<root>"),), "utf-8")


def test_run_chunk_quarantine_and_failure_paths(tmp_path: Path) -> None:
    data = (
        b"<root>"
        b"<item><id>1</id><price>10</price></item>"
        b"<item><id>2</id><price>bad</price></item>"
        b"<item><id>3</id><price>30</price></item>"
        b"</root>"
    )
    source = write_bytes(tmp_path, data)
    fields = {"id": {"path": "id"}, "price": {"path": "price", "type": "int"}}
    quarantine = make_config("/root/item", fields, on_error="quarantine")
    abort = make_config("/root/item", fields)

    shard_dir = tmp_path / "shards-q"
    shard_dir.mkdir()
    result = _run_chunk(str(source), _chunk_for(data), quarantine, "csv", 100, str(shard_dir))
    assert result.error is None
    assert result.records == 3
    assert result.rows == 2
    assert result.rejected == 1

    shard_dir = tmp_path / "shards-a"
    shard_dir.mkdir()
    result = _run_chunk(str(source), _chunk_for(data), abort, "csv", 100, str(shard_dir))
    assert result.error is not None
    assert result.error["type"] == "FieldTypeError"

    shard_dir = tmp_path / "shards-mismatch"
    shard_dir.mkdir()
    result = _run_chunk(
        str(source), _chunk_for(data, record_count=99), quarantine, "csv", 100, str(shard_dir)
    )
    assert result.error is not None
    assert result.error["type"] == "ConfigError"

    shard_dir = tmp_path / "shards-parquet"
    shard_dir.mkdir()
    result = _run_chunk(
        str(source), _chunk_for(data, record_count=99), quarantine, "parquet", 100, str(shard_dir)
    )
    assert result.error is not None
    assert result.error["type"] == "ConfigError"


def test_run_parallel_extract_argument_and_scan_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    config = make_config()
    args = SimpleNamespace(
        source=str(source),
        output=str(tmp_path / "out.csv"),
        workers=2,
        format=None,
        batch_size=0,
    )
    outcome = run_parallel_extract(args, config)
    assert isinstance(outcome.error, WriterError)

    args.batch_size = 5000
    outcome = run_parallel_extract(args, replace(config, fields=()))
    assert isinstance(outcome.error, WriterError)

    chunks = [
        Chunk(0, 0, 1, 1, 0, (Ancestor("root", b"<root>"),), "utf-8"),
        Chunk(1, 1, 2, 1, 5, (Ancestor("root", b"<root>"),), "utf-8"),
    ]
    monkeypatch.setattr(parallel, "scan_chunks", lambda *_args, **_kwargs: chunks)
    outcome = run_parallel_extract(args, config)
    assert isinstance(outcome.error, ConfigError)

    monkeypatch.setattr(parallel, "scan_chunks", lambda *_args, **_kwargs: [chunks[0]])
    monkeypatch.setattr(
        parallel,
        "_write_csv_header",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk")),
    )
    outcome = run_parallel_extract(args, config)
    assert isinstance(outcome.error, WriterError)


class _RecordingProgress:
    def __init__(self) -> None:
        self.ticks: list[tuple[int, int, int]] = []
        self.finished: list[tuple[int, int, int]] = []

    def tick(self, records: int, rows: int, rejected: int) -> None:
        self.ticks.append((records, rows, rejected))

    def finish(self, records: int, rows: int, rejected: int) -> None:
        self.finished.append((records, rows, rejected))


class _FailingTickProgress(_RecordingProgress):
    def tick(self, _records: int, _rows: int, _rejected: int) -> None:
        raise RuntimeError("tick failed")


def test_run_parallel_extract_progress_and_publication(tmp_path: Path) -> None:
    data = b"<root><item><id>1</id></item><item><id>2</id></item></root>"
    source = write_bytes(tmp_path, data)
    config = make_config()
    output = tmp_path / "out.csv"
    args = SimpleNamespace(
        source=str(source),
        output=str(output),
        workers=2,
        format=None,
        batch_size=5000,
    )
    progress = _RecordingProgress()
    outcome = run_parallel_extract(args, config, progress)  # type: ignore[arg-type]
    assert outcome.error is None
    assert output.exists()
    assert outcome.stats.records_processed == 2
    assert progress.ticks
    assert progress.finished == [(2, 2, 0)]

    directory_output = tmp_path / "outdir.csv"
    directory_output.mkdir()
    directory_args = SimpleNamespace(
        source=str(source),
        output=str(directory_output),
        workers=2,
        format=None,
        batch_size=5000,
    )
    outcome = run_parallel_extract(directory_args, config)
    assert isinstance(outcome.error, WriterError)

    failing = _FailingTickProgress()
    outcome = run_parallel_extract(args, config, failing)  # type: ignore[arg-type]
    assert isinstance(outcome.error, RuntimeError)
    assert failing.finished

    parquet_output = tmp_path / "out.parquet"
    parquet_args = SimpleNamespace(
        source=str(source),
        output=str(parquet_output),
        workers=2,
        format=None,
        batch_size=5000,
    )
    failing_parquet = _FailingTickProgress()
    outcome = run_parallel_extract(parquet_args, config, failing_parquet)  # type: ignore[arg-type]
    assert isinstance(outcome.error, RuntimeError)
    assert failing_parquet.finished


def test_run_parallel_extract_worker_error_with_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = write_bytes(tmp_path, b"<root><item><id>1</id></item></root>")
    config = make_config()
    for suffix in ("csv", "parquet"):
        output = tmp_path / f"out.{suffix}"
        args = SimpleNamespace(
            source=str(source),
            output=str(output),
            workers=2,
            format=None,
            batch_size=5000,
        )
        monkeypatch.setattr(
            parallel,
            "iter_chunk_results",
            lambda *_args, **_kwargs: iter(
                [
                    ChunkResult(
                        0,
                        0,
                        1,
                        0,
                        {"type": "ConfigError", "message": "worker failed"},
                    )
                ]
            ),
        )
        progress = _RecordingProgress()
        outcome = run_parallel_extract(args, config, progress)  # type: ignore[arg-type]
        assert isinstance(outcome.error, ConfigError)
        assert progress.finished
