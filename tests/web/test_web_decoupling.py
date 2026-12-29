"""WS10-A: the web workbench uses the neutral model, never the desktop package.

``gigaxml.web`` imports the shared Qt-free modules from :mod:`gigaxml.workbench`; it must
not import :mod:`gigaxml.gui` directly or transitively. The runtime test measures that in
a fresh interpreter with PySide6 blocked, so a hidden Qt dependency fails here rather
than only on a machine without the ``gui`` extra. The shared model is also checked
directly for parser and desktop imports so moving a module out of ``gui`` cannot move it
outside the parser-free boundary.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

from tests.integration.test_gui_no_parsing import forbidden_uses

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = REPO_ROOT / "src" / "gigaxml" / "web"
WORKBENCH_ROOT = REPO_ROOT / "src" / "gigaxml" / "workbench"


def _sources(root: Path) -> list[Path]:
    sources = sorted(root.rglob("*.py"))
    assert sources, f"no Python under {root}"
    return sources


def _forbidden_imports(tree: ast.AST, roots: tuple[str, ...]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(alias.name == root or alias.name.startswith(root + ".") for root in roots):
                    found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if any(module == root or module.startswith(root + ".") for root in roots):
                found.append((node.lineno, module))
            elif module == "gigaxml":
                for alias in node.names:
                    target = f"gigaxml.{alias.name}"
                    if target in roots:
                        found.append((node.lineno, target))
    return found


def test_no_module_under_web_imports_the_desktop_package() -> None:
    roots = ("gigaxml.gui", "PySide6", "shiboken6")
    findings = [
        f"{path}:{line}: imports {module!r}"
        for path in _sources(WEB_ROOT)
        for line, module in _forbidden_imports(ast.parse(path.read_text(encoding="utf-8")), roots)
    ]
    assert not findings, "the web process must not import gigaxml.gui:\n" + "\n".join(findings)


def test_no_module_under_workbench_imports_a_surface_or_a_parser() -> None:
    roots = (
        "gigaxml.gui",
        "gigaxml.web",
        "gigaxml.cli",
        "gigaxml.config",
        "PySide6",
        "shiboken6",
    )
    findings: list[str] = []
    for path in _sources(WORKBENCH_ROOT):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, reason in forbidden_uses(tree):
            findings.append(f"{path}:{line}: {reason}")
        for line, module in _forbidden_imports(tree, roots):
            findings.append(f"{path}:{line}: imports {module!r}")
    assert not findings, "the shared workbench model must stay neutral:\n" + "\n".join(findings)


def test_importing_the_web_server_works_with_pyside6_blocked() -> None:
    script = f"""
import sys
sys.path.insert(0, {str(REPO_ROOT / "src")!r})

class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {{"PySide6", "shiboken6"}}:
            raise ImportError(f"PySide6 is blocked for this test: {{name}}")
        return None

sys.meta_path.insert(0, Blocker())
import gigaxml.web
import gigaxml.web.server

gui = sorted(
    name for name in sys.modules
    if name == "gigaxml.gui" or name.startswith("gigaxml.gui.")
)
assert gui == [], f"importing gigaxml.web.server loaded {{gui}}"
try:
    import PySide6
except ImportError as exc:
    assert "blocked" in str(exc)
else:
    raise AssertionError("PySide6 imported despite the blocker")
print("ok")
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO_ROOT),
    )
    assert completed.returncode == 0, completed.stderr[-800:]
    assert completed.stdout.strip() == "ok"
