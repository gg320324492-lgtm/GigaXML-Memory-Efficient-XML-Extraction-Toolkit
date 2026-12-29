"""Compatibility shim for :mod:`gigaxml.workbench.recent_files`.

The implementation moved to the neutral :mod:`gigaxml.workbench` package so the
web workbench can share it without importing :mod:`gigaxml.gui`; this module keeps
the historical import path as an alias for existing callers.
"""

import sys

from gigaxml.workbench import recent_files as _implementation

sys.modules[__name__] = _implementation
