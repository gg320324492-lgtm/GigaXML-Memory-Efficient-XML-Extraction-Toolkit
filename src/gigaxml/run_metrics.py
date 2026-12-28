"""Peak-RSS measurement, without importing a parser.

The OS high-water-mark readers live here so the CLI's run-report machinery and the
desktop's history view can read a peak without importing :mod:`gigaxml.run` (which
imports ``lxml``). :mod:`gigaxml.run` re-exports every name defined here.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Final

__all__ = [
    "_vmhwm_mib",
    "peak_rss_mb",
    "peak_rss_source",
]

_MB: Final = 1024 * 1024


def peak_rss_mb() -> float | None:
    """The OS high-water mark for this process, in MiB -- or ``None``.

    **``None`` means "this platform cannot tell", and it is load-bearing.** A run report
    that filled an unavailable peak with ``0.0`` would be worse than one that omitted it:
    a reader scanning for regressions would see a memory figure that is obviously
    impossible, or -- worse, once downstream code stopped being surprised by it -- would
    treat "we could not measure" as "it used nothing". A missing measurement has to look
    missing.

    Three platforms, and none of them guess:

    * **Windows** reads ``PeakWorkingSetSize`` through ``psapi``.
    * **Linux** reads ``VmHWM`` from ``/proc/self/status``, which the kernel labels in
      kibibytes. Not ``getrusage``: its ``ru_maxrss`` unit is kilobytes on Linux and
      bytes on the BSDs, and a runner that reports bytes where kilobytes were expected
      produces a number 1024 times too large, which looks like a 4 GiB peak in a process
      that never allocated 4 GiB. The kernel's own file says which unit it is in.
    * **macOS** is the one place ``getrusage`` is used, because there is no
      ``/proc``, and its ``ru_maxrss`` is documented in bytes.
    """
    chosen = _peak_reader()
    return None if chosen is None else chosen[1]()


def peak_rss_source() -> str | None:
    """The name of the OS counter :func:`peak_rss_mb` reads here, or ``None``.

    A measurement nobody can name is a measurement nobody can check, and a reader
    deciding whether a peak figure means anything has to know which counter produced
    it before they know what it was. Both functions go through :func:`_peak_reader`, so
    the number and the name describing it cannot come from different platforms: a
    harness that typed its own "which counter is this" string is the second copy of a
    fact that rots, which is how a run that quietly fell back to current RSS came to
    be filed as a peak measurement.
    """
    chosen = _peak_reader()
    return None if chosen is None else chosen[0]


def _peak_reader() -> tuple[str, Callable[[], float | None]] | None:
    """``(counter name, reader)`` for this platform, or ``None`` where there is neither.

    The one place the platform is decided. :func:`peak_rss_mb` and
    :func:`peak_rss_source` are two views of the same choice, so splitting the branch
    in two would let the name say one platform while the number came from another.
    """
    if sys.platform == "win32":
        return ("PeakWorkingSetSize (psapi GetProcessMemoryInfo)", _windows_peak_working_set_mb)
    if sys.platform.startswith("linux"):
        return ("VmHWM (/proc/self/status)", _linux_vmhwm_mb)
    try:
        import resource
    except ImportError:  # pragma: no cover - no getrusage on this platform
        return None
    ru_maxrss = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # noqa: E731
    if sys.platform == "darwin":
        return ("ru_maxrss (getrusage RUSAGE_SELF, bytes)", lambda: ru_maxrss() / _MB)
    # The BSDs report kilobytes; see the docstring above for why this is not a constant.
    return ("ru_maxrss (getrusage RUSAGE_SELF, KiB)", lambda: ru_maxrss() / 1024)


def _vmhwm_mib(status_text: str) -> float | None:
    """``VmHWM`` out of ``/proc/self/status`` text, in MiB, or ``None``.

    Split out from the file read so the parsing and the unit conversion are testable on
    any platform. They are exactly the two things that can be wrong about a Linux
    reading, and a Linux-only branch cannot be exercised from a Windows checkout --
    which is how a wrong unit reached a runner and turned a fresh interpreter into a
    4.2 GiB peak with every other assertion still green.

    ``VmHWM`` is the kernel's peak resident set. The kernel prints it in kibibytes and
    says so on the same line, which is the whole reason this reads the file instead of
    calling ``getrusage``: that function's ``ru_maxrss`` unit is kilobytes on Linux and
    bytes on the BSDs, so code that assumes one is right on the other by a factor of
    1024, and 1024 looks like a plausible-looking number rather than an obvious bug.
    """
    for line in status_text.splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) / 1024
    return None


def _linux_vmhwm_mb() -> float | None:
    """Read ``/proc/self/status`` and hand it to :func:`_vmhwm_mib`."""
    try:
        return _vmhwm_mib(Path("/proc/self/status").read_text(encoding="ascii"))
    except (OSError, ValueError, IndexError):
        return None


def _windows_peak_working_set_mb() -> float | None:  # pragma: no cover - Windows only
    """``PeakWorkingSetSize`` in MiB, or ``None`` if the call fails."""
    import ctypes
    from ctypes import wintypes

    class _Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = _Counters()
    counters.cb = ctypes.sizeof(counters)
    handle = ctypes.windll.kernel32.GetCurrentProcess()  # type: ignore[attr-defined]
    read = ctypes.windll.psapi.GetProcessMemoryInfo  # type: ignore[attr-defined]
    # The signatures are declared, and that is not decoration. Without them ctypes
    # assumes every argument is a 32-bit int, which truncates the 64-bit pseudo-handle
    # GetCurrentProcess returns; the call then fails, returns 0, and a reader that
    # treats that as "no measurement" silently falls back to current RSS -- which is a
    # different quantity that happens to be available. Declared, it returns TRUE.
    read.restype = wintypes.BOOL
    read.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
    ok = read(handle, ctypes.byref(counters), counters.cb)
    if not ok:  # pragma: no cover - the call has no failure mode in practice
        return None
    return counters.PeakWorkingSetSize / _MB
