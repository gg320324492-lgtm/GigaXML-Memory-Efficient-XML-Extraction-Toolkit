"""Compatibility shim for :mod:`gigaxml.workbench.run_state`.

The state model moved to the neutral :mod:`gigaxml.workbench` package so the web
workbench can share it without importing :mod:`gigaxml.gui`. This module keeps the
historical import path and its own ``__file__`` under ``gigaxml.gui``, which the GUI
architecture guard uses to find the package root.
"""

from __future__ import annotations

import sys
import types

from gigaxml.workbench import run_state as _implementation


class _ReexportModule(types.ModuleType):
    """Forward attribute reads and writes to the canonical workbench module."""

    def __getattr__(self, name: str) -> object:
        return getattr(_implementation, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(_implementation, name, value)

    def __dir__(self) -> list[str]:
        return dir(_implementation)


sys.modules[__name__].__class__ = _ReexportModule
