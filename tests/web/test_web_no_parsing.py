"""The web process must never load a parser either.

The desktop window's guard (``tests/integration/test_gui_no_parsing.py``) is reused here
rather than copied: the same AST checker, the same banned modules and names, pointed at
``src/gigaxml/web``. Two more modules are refused on top of that list as a conservative
guard: ``gigaxml.config`` imports ``gigaxml.parser.streaming``, and ``gigaxml.cli`` is
kept banned even though WS4 made its module scope parser-free, because the command
handlers it dispatches to still import the parser.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.integration.test_gui_no_parsing import (
    _import_statements,
    _module_name,
    _module_sources,
    _resolve_known,
    forbidden_uses,
    transitive_parser_modules,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = REPO_ROOT / "src" / "gigaxml" / "web"

#: Modules that reach a parser through an import of their own.
_TRANSITIVE_PARSER_MODULES = frozenset({"gigaxml.cli", "gigaxml.config"})


def web_sources() -> list[Path]:
    sources = sorted(WEB_ROOT.rglob("*.py"))
    assert sources, "the guard found no web modules, so it is not covering the tree"
    return sources


def _transitive_imports(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _TRANSITIVE_PARSER_MODULES:
                    found.append((node.lineno, f"imports {alias.name!r}"))
        elif isinstance(node, ast.ImportFrom) and node.module in _TRANSITIVE_PARSER_MODULES:
            found.append((node.lineno, f"imports from {node.module!r}"))
    return found


def test_no_module_under_web_imports_a_parser() -> None:
    findings: list[str] = []
    for path in web_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, reason in forbidden_uses(tree):
            findings.append(f"{path}:{line}: {reason}")
        for line, reason in _transitive_imports(tree):
            findings.append(f"{path}:{line}: {reason}")
    assert not findings, "the web process must never parse a document:\n" + "\n".join(findings)


def test_no_module_under_web_imports_any_parser_transitive_module() -> None:
    """The computed graph catches a new transitive path without a hand-written list."""
    parser_modules = transitive_parser_modules()
    known = set(_module_sources())
    findings: list[str] = []
    for path in web_sources():
        module = _module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, name in _import_statements(tree, module):
            if name == "lxml" or name.startswith("lxml."):
                target = "lxml"
            elif name == "gigaxml.parser" or name.startswith("gigaxml.parser."):
                target = "gigaxml.parser"
            else:
                target = _resolve_known(name, known)
            if target is not None and target in parser_modules and target != module:
                findings.append(f"{path}:{line}: imports {target!r} (which loads a parser)")
    assert not findings, "the web process must never load a parser:\n" + "\n".join(findings)


def test_the_guard_covers_the_server_and_the_job_runner() -> None:
    names = {path.name for path in web_sources()}
    assert {"server.py", "jobs.py", "workspace.py"} <= names


def test_the_guard_catches_each_way_of_reaching_a_parser() -> None:
    for source in (
        "from lxml import etree\n",
        "from gigaxml.parser.streaming import StreamingRecordReader\n",
        "from gigaxml.inspect import inspect_document\n",
        "from gigaxml.sample import sample_records\n",
        "import gigaxml.cli\n",
        "from gigaxml.config import load_config\n",
    ):
        tree = ast.parse(source)
        assert forbidden_uses(tree) or _transitive_imports(tree), source


def test_the_web_server_drives_the_cli_as_a_child_process() -> None:
    source = (WEB_ROOT / "server.py").read_text(encoding="utf-8")
    assert "CliProcess" in source or "run_to_completion" in source
    assert "gigaxml.workbench.cli_process" in source
    assert "gigaxml.gui" not in source
