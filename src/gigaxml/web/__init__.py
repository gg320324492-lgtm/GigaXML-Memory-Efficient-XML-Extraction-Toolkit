"""The GigaXML web workbench: a local web UI over the CLI.

**The engine is not here.** Every document operation -- ``inspect``, ``sample`` and
``extract`` -- runs the CLI as a child process through
:class:`gigaxml.workbench.cli_process.CliProcess`, exactly as the desktop window does. Nothing
in this package opens an XML file, imports a parser, or holds a record in memory. The
web process reads metadata, YAML configs and the CLI's own reports, and nothing else.

**The HTTP layer is the standard library.** :mod:`gigaxml.web.server` is a
``ThreadingHTTPServer`` with a small JSON API, a static file handler and a
server-sent-events stream for a running job. There is no web framework to install.

**The state files are the desktop window's.** Recent documents, saved configs,
preferences and job history live in the same per-user state directory the GUI uses
(``GIGAXML_GUI_STATE_DIR`` overrides it), through the same Qt-free store classes, so a
document opened in one surface is in the other's recent list.
"""

from __future__ import annotations

__all__: list[str] = []
