"""Opt-in parallel extraction: correctness matrix, errors, formats and spawn."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from gigaxml.cli import main
from gigaxml.config import load_config
from gigaxml.errors import ConfigError
from gigaxml.parallel import (
    MAX_WORKERS,
    MEMORY_BUDGET_MIB_PER_WORKER,
    resolve_workers,
    scan_chunks,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

SIMPLE_FIELDS = {"id": {"path": "id"}, "body": {"path": "body"}}
SIX_FIELDS = {
    "id": {"path": "@id"},
    "type": {"path": "@type"},
    "name": {"path": "name"},
    "category": {"path": "category"},
    "price": {"path": "price", "type": "float"},
    "manufacturer": {"path": "manufacturer/name"},
}


def write_config(tmp_path: Path, data: dict[str, object], name: str = "config.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def run_extract(
    source: Path | str,
    config: Path,
    output: Path,
    *extra: str,
) -> int:
    return main(["extract", str(source), "-c", str(config), "-o", str(output), *extra])


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_report(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def make_large_xml(
    path: Path,
    count: int,
    *,
    comment: bool = False,
    bad_ids: set[int] | None = None,
) -> None:
    bad = bad_ids or set()
    with path.open("w", encoding="utf-8") as handle:
        handle.write('<?xml version="1.0" encoding="UTF-8"?>\n<catalog>\n')
        if comment:
            handle.write("<!-- a comment before the records -->\n")
        handle.write("  <products>\n")
        for index in range(count):
            record_id = "bad" if index in bad else str(index)
            handle.write(
                f'    <product id="{record_id}" type="physical">\n'
                f"      <name>Name {index}</name>\n"
                f"      <category>cat-{index % 7}</category>\n"
                f"      <price>{index}.50</price>\n"
                f"      <manufacturer><name>Maker {index % 11}</name></manufacturer>\n"
                "    </product>\n"
            )
        handle.write("  </products>\n</catalog>\n")


def test_workers_one_is_byte_identical_to_default(tmp_path: Path) -> None:
    config = write_config(tmp_path, {"record": "/catalog/products/product", "fields": SIX_FIELDS})
    default = tmp_path / "default.csv"
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    source = FIXTURES / "two_records.xml"

    assert run_extract(source, config, default) == 0
    assert run_extract(source, config, one, "--workers", "1") == 0
    assert run_extract(source, config, two, "--workers", "2") == 0
    assert default.read_bytes() == one.read_bytes() == two.read_bytes()


def test_parallel_matches_single_process_for_default_and_prefixed_namespaces(
    tmp_path: Path,
) -> None:
    uri = "urn:example:shop"
    default_config = write_config(
        tmp_path,
        {
            "record": "/catalog/products/product",
            "namespaces": {"": uri},
            "fields": {"id": {"path": "@id"}, "name": {"path": "name"}},
        },
        "default.json",
    )
    prefixed_config = write_config(
        tmp_path,
        {
            "record": "/s:catalog/s:products/s:product",
            "namespaces": {"s": uri},
            "fields": {"id": {"path": "@id"}, "name": {"path": "s:name"}},
        },
        "prefixed.json",
    )
    for name, config in (
        ("extract_default_ns.xml", default_config),
        ("extract_prefixed_ns.xml", prefixed_config),
    ):
        one = tmp_path / f"{name}.one.csv"
        two = tmp_path / f"{name}.two.csv"
        assert run_extract(FIXTURES / name, config, one, "--workers", "1") == 0
        assert run_extract(FIXTURES / name, config, two, "--workers", "2") == 0
        assert one.read_bytes() == two.read_bytes()


def test_parallel_handles_nested_namespace_declarations(tmp_path: Path) -> None:
    source = tmp_path / "nested_ns.xml"
    source.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<root xmlns="urn:outer" xmlns:p="urn:inner">\n'
        '  <items xmlns:q="urn:inner">\n'
        '    <p:item id="1"><q:name>one</q:name></p:item>\n'
        '    <p:item id="2"><q:name>two</q:name></p:item>\n'
        "  </items>\n"
        "</root>\n",
        encoding="utf-8",
    )
    config = write_config(
        tmp_path,
        {
            "record": "/root/items/p:item",
            "namespaces": {"": "urn:outer", "p": "urn:inner"},
            "fields": {"id": {"path": "@id"}, "name": {"path": "p:name"}},
        },
    )
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(source, config, one, "--workers", "1") == 0
    assert run_extract(source, config, two, "--workers", "2") == 0
    assert one.read_bytes() == two.read_bytes()
    assert b"one" in two.read_bytes() and b"two" in two.read_bytes()


def test_parallel_handles_cdata_comments_pi_and_mixed_content(tmp_path: Path) -> None:
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    sources = {
        "cdata.xml": (FIXTURES / "cdata.xml").read_text(encoding="utf-8"),
        "mixed_content.xml": (FIXTURES / "mixed_content.xml").read_text(encoding="utf-8"),
        "markup.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<!-- leading comment -->\n"
            "<?before-root instruction?>\n"
            "<root><!-- between -->"
            "<item><id>1</id><body>a<!-- inside -->b</body></item>"
            "<?inside-record instruction?>"
            "<item><id>2</id><body><![CDATA[x < y & z]]></body></item>"
            "</root>\n"
        ),
    }
    for name, text in sources.items():
        source = tmp_path / name
        source.write_text(text, encoding="utf-8")
        one = tmp_path / f"{name}.one.csv"
        two = tmp_path / f"{name}.two.csv"
        assert run_extract(source, config, one, "--workers", "1") == 0
        assert run_extract(source, config, two, "--workers", "2") == 0
        assert one.read_bytes() == two.read_bytes()


def test_parallel_handles_nested_same_name_records(tmp_path: Path) -> None:
    source = tmp_path / "nested.xml"
    source.write_text(
        "<root>"
        "<item><id>1</id><body><item><id>inner</id><body>nested</body></item></body></item>"
        "<item><id>2</id><body>plain</body></item>"
        "</root>\n",
        encoding="utf-8",
    )
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(source, config, one, "--workers", "1") == 0
    assert run_extract(source, config, two, "--workers", "2") == 0
    assert one.read_bytes() == two.read_bytes()


def test_parallel_rejects_dtd_and_entity_markup(tmp_path: Path) -> None:
    source = tmp_path / "dtd.xml"
    source.write_text(
        '<!DOCTYPE root [<!ENTITY x "y">]><root><item><id>1</id><body>&x;</body></item></root>',
        encoding="utf-8",
    )
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    output = tmp_path / "out.csv"
    report = tmp_path / "report.json"
    assert run_extract(source, config, output, "--workers", "2", "--report", str(report)) == 1
    assert not output.exists()
    assert not list(tmp_path.glob("*.tmp"))
    data = read_report(report)
    assert data["error"]["type"] == "ConfigError"
    assert "DTD/entity" in data["error"]["message"]


def test_parallel_rejects_gzip_stdin_checkpoint_missing_and_flat_path(tmp_path: Path) -> None:
    source = tmp_path / "in.xml"
    source.write_text("<root><item><id>1</id><body>a</body></item></root>", encoding="utf-8")
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    output = tmp_path / "out.csv"

    gzip_source = tmp_path / "in.xml.gz"
    gzip_source.write_bytes(b"\x1f\x8b\x08\x00")
    assert run_extract(gzip_source, config, output, "--workers", "2") == 1
    assert not output.exists()

    assert run_extract("-", config, output, "--workers", "2") == 1
    assert not output.exists()

    assert run_extract(source, config, output, "--workers", "2", "--checkpoint-every", "1") == 1
    assert not output.exists()

    missing = tmp_path / "missing.xml"
    assert run_extract(missing, config, output, "--workers", "2") == 1
    assert not output.exists()

    flat_config = write_config(tmp_path, {"record": "/root", "fields": {"id": {"path": "item/id"}}})
    assert run_extract(source, flat_config, output, "--workers", "2") == 1
    assert not output.exists()


def test_parallel_quarantine_order_and_global_index_across_chunks(tmp_path: Path) -> None:
    source = tmp_path / "quarantine.xml"
    make_large_xml(source, 3000, bad_ids={2, 1000, 2999})
    config = write_config(
        tmp_path,
        {
            "record": "/catalog/products/product",
            "on_error": "quarantine",
            "fields": {"id": {"path": "@id", "type": "int"}, "name": {"path": "name"}},
        },
    )
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    one_report = tmp_path / "one.json"
    two_report = tmp_path / "two.json"
    assert run_extract(source, config, one, "--workers", "1", "--report", str(one_report)) == 0
    assert run_extract(source, config, two, "--workers", "2", "--report", str(two_report)) == 0
    assert one.read_bytes() == two.read_bytes()
    rejected = [
        json.loads(line)
        for line in (tmp_path / "rejected.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [entry["index"] for entry in rejected] == [3, 1001, 3000]
    assert all(entry["error"] == "FieldTypeError" for entry in rejected)
    report = read_report(two_report)
    assert report["records"]["accepted"] == 2997
    assert report["records"]["rejected"] == 3
    assert report["records"]["seen"] == 3000


def test_parallel_error_serialization_and_atomic_output(tmp_path: Path) -> None:
    source = tmp_path / "bad.xml"
    make_large_xml(source, 3000, bad_ids={1000})
    config = write_config(
        tmp_path,
        {
            "record": "/catalog/products/product",
            "fields": {"id": {"path": "@id", "type": "int"}, "name": {"path": "name"}},
        },
    )
    output = tmp_path / "out.csv"
    report = tmp_path / "report.json"
    assert run_extract(source, config, output, "--workers", "2", "--report", str(report)) == 1
    assert not output.exists()
    assert not list(tmp_path.glob("*.tmp"))
    data = read_report(report)
    assert data["error"]["type"] == "FieldTypeError"
    assert "raw value 'bad'" in data["error"]["message"]


def test_parallel_malformed_xml_reports_xml_syntax_error(tmp_path: Path) -> None:
    source = tmp_path / "broken.xml"
    source.write_text(
        "<root><item><id>1</id><body>a</body></item><item><id>2</id></root>",
        encoding="utf-8",
    )
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    output = tmp_path / "out.csv"
    report = tmp_path / "report.json"
    assert run_extract(source, config, output, "--workers", "2", "--report", str(report)) == 1
    assert not output.exists()
    assert read_report(report)["error"]["type"] == "XMLSyntaxError"


def test_parallel_formats_match_single_process(tmp_path: Path) -> None:
    source = tmp_path / "formats.xml"
    make_large_xml(source, 1200)
    config = write_config(
        tmp_path,
        {
            "record": "/catalog/products/product",
            "fields": {"id": {"path": "@id"}, "name": {"path": "name"}},
        },
    )
    for suffix in ("csv", "jsonl", "parquet"):
        one = tmp_path / f"one.{suffix}"
        two = tmp_path / f"two.{suffix}"
        assert run_extract(source, config, one, "--workers", "1") == 0
        assert run_extract(source, config, two, "--workers", "2") == 0
        assert one.read_bytes() == two.read_bytes()


def test_parallel_full_field_layer_sha_matches_single_process(tmp_path: Path) -> None:
    source = tmp_path / "large.xml"
    make_large_xml(source, 22000)
    assert source.stat().st_size > 4 * 1024 * 1024
    config = write_config(tmp_path, {"record": "/catalog/products/product", "fields": SIX_FIELDS})
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(source, config, one, "--workers", "1") == 0
    assert run_extract(source, config, two, "--workers", "2") == 0
    assert digest(one) == digest(two)
    assert two.read_text(encoding="utf-8").count("\n") == 22001


def test_parallel_large_file_with_comment_falls_back_to_general_scanner(tmp_path: Path) -> None:
    source = tmp_path / "commented.xml"
    make_large_xml(source, 22000, comment=True)
    assert source.stat().st_size > 4 * 1024 * 1024
    config = write_config(tmp_path, {"record": "/catalog/products/product", "fields": SIX_FIELDS})
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(source, config, one, "--workers", "1") == 0
    assert run_extract(source, config, two, "--workers", "2") == 0
    assert one.read_bytes() == two.read_bytes()


def test_parallel_latin1_matches_and_utf16_is_refused(tmp_path: Path) -> None:
    latin = tmp_path / "latin.xml"
    latin.write_bytes(
        '<?xml version="1.0" encoding="ISO-8859-1"?>\n'
        "<root><item><id>1</id><body>caf\xe9</body></item>"
        "<item><id>2</id><body>na\xefve</body></item></root>\n".encode("latin-1")
    )
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(latin, config, one, "--workers", "1") == 0
    assert run_extract(latin, config, two, "--workers", "2") == 0
    assert one.read_bytes() == two.read_bytes()

    utf16 = tmp_path / "utf16.xml"
    utf16.write_bytes(
        '<?xml version="1.0" encoding="UTF-16"?><root><item><id>1</id></item></root>'.encode(
            "utf-16"
        )
    )
    output = tmp_path / "utf16.csv"
    assert run_extract(utf16, config, output, "--workers", "2") == 1
    assert not output.exists()


def test_parallel_empty_and_single_record_documents(tmp_path: Path) -> None:
    config = write_config(tmp_path, {"record": "/root/item", "fields": SIMPLE_FIELDS})
    empty = tmp_path / "empty.xml"
    empty.write_text("<root/>", encoding="utf-8")
    output = tmp_path / "empty.csv"
    assert run_extract(empty, config, output, "--workers", "2") == 1
    assert not output.exists()

    single = tmp_path / "single.xml"
    single.write_text("<root><item><id>1</id><body>a</body></item></root>", encoding="utf-8")
    one = tmp_path / "one.csv"
    two = tmp_path / "two.csv"
    assert run_extract(single, config, one, "--workers", "1") == 0
    assert run_extract(single, config, two, "--workers", "2") == 0
    assert one.read_bytes() == two.read_bytes()


def test_parallel_worker_cap_and_memory_budget() -> None:
    assert MAX_WORKERS == 16
    assert MEMORY_BUDGET_MIB_PER_WORKER == 35
    assert resolve_workers(1) == 1
    assert resolve_workers(1000) == min(MAX_WORKERS, os.cpu_count() or 1)
    with pytest.raises(ConfigError):
        resolve_workers(0)


def test_parallel_scan_chunks_are_contiguous_and_cover_every_record(tmp_path: Path) -> None:
    source = tmp_path / "chunks.xml"
    make_large_xml(source, 22000)
    config = load_config(
        write_config(tmp_path, {"record": "/catalog/products/product", "fields": SIX_FIELDS})
    )
    chunks = scan_chunks(source, config, 2)
    assert len(chunks) > 1
    assert chunks[0].start_index == 0
    assert sum(chunk.record_count for chunk in chunks) == 22000
    for previous, current in itertools.pairwise(chunks):
        assert current.byte_start >= previous.byte_end
        assert current.start_index == previous.start_index + previous.record_count
