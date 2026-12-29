"""The Qt-free workbench model shared by the desktop window and the web workbench.

Every module here is plain Python: no PySide6, no XML parser and no HTTP server. Both
:mod:`gigaxml.gui` and :mod:`gigaxml.web` depend on this package, so nothing here may
import either surface. The historical ``gigaxml.gui.<module>`` paths remain as thin
compatibility shims for the modules that used to live under the desktop package.
"""

from __future__ import annotations

__all__: list[str] = []
