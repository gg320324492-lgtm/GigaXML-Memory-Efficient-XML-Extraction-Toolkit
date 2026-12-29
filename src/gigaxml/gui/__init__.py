"""The desktop application.

The Qt-free workbench model lives in :mod:`gigaxml.workbench`; this package keeps the
window and thin compatibility shims for the modules that moved. Importing
:mod:`gigaxml.gui` itself does not need PySide6: only the modules that build windows
import Qt, and only the ``gui`` extra installs it.
"""
