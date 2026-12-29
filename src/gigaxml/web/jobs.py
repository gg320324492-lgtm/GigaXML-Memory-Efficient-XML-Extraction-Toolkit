"""One CLI child process per job, with an event log a browser can follow.

**The child is driven exactly as the desktop window drives it.** :class:`CliProcess` owns
the process, parses the CLI's progress lines on its reader thread and reports the outcome
through ``on_finished``; this module only records what those callbacks say and wakes the
server-sent-events readers waiting on it. Nothing here parses XML or reads a document.

**The memory curve is sampled from the operating system, not guessed.** The CLI's
progress lines carry counts and elapsed time, never resident memory, so a live memory
chart needs the child's working set. :func:`process_rss_mb` reads it with the standard
library only: ``/proc/<pid>/status`` on Linux, ``GetProcessMemoryInfo`` through
``ctypes`` on Windows, and ``ps`` elsewhere. A platform that cannot answer returns
``None`` and the chart simply has no point -- never a zero pretending to be a measurement.

**Events are kept, not just broadcast.** A browser that connects a moment after the job
started (or reconnects with ``Last-Event-ID``) replays from the log, so a fast job cannot
finish before its page is listening.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gigaxml.inspection.report import parse_report
from gigaxml.workbench.cli_process import CliProcess, RunResult
from gigaxml.workbench.progress import Progress, format_eta
from gigaxml.workbench.run_state import RunState

__all__ = [
    "Job",
    "JobManager",
    "failure_message",
    "process_rss_mb",
]

#: How many finished jobs to keep in memory. Enough to reopen a recent run's report
#: without keeping every run of a long session alive.
DEFAULT_MAX_JOBS = 50

#: How often the memory sampler reads the child's working set.
MEMORY_SAMPLE_SECONDS = 0.5

#: How many log lines and memory samples one job keeps. Bounded so a run that prints a
#: warning per record cannot grow the server's memory without limit.
MAX_LOG_LINES = 1000
MAX_MEMORY_SAMPLES = 1200


def _windows_rss_mb(pid: int) -> float | None:
    """Working set of ``pid`` through ``psapi.GetProcessMemoryInfo``."""

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int

    handle = kernel32.OpenProcess(0x1000, 0, int(pid))
    if not handle:
        return None
    try:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        return counters.WorkingSetSize / (1024 * 1024)
    finally:
        kernel32.CloseHandle(handle)


def _linux_rss_mb(pid: int) -> float | None:
    try:
        text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) / 1024
    return None


def _ps_rss_mb(pid: int) -> float | None:
    try:
        completed = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = completed.stdout.strip()
    if not text:
        return None
    try:
        return int(text.split()[0]) / 1024
    except (ValueError, IndexError):
        return None


def _windows_children() -> dict[int, list[int]]:
    """Parent pid -> child pids, from a Toolhelp process snapshot."""

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_ulong),
            ("cntUsage", ctypes.c_ulong),
            ("th32ProcessID", ctypes.c_ulong),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_ulong),
            ("cntThreads", ctypes.c_ulong),
            ("th32ParentProcessID", ctypes.c_ulong),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_ulong),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return {}
    children: dict[int, list[int]] = {}
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return children


def _linux_children(pid: int) -> list[int]:
    try:
        text = Path(f"/proc/{pid}/task/{pid}/children").read_text(encoding="utf-8")
    except OSError:
        return []
    return [int(part) for part in text.split() if part.isdigit()]


def _ps_tree_rss_mb(pid: int) -> float | None:
    try:
        completed = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,rss="],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    children: dict[int, list[int]] = {}
    rss: dict[int, int] = {}
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            process_id, parent_id, kib = (int(part) for part in parts)
            children.setdefault(parent_id, []).append(process_id)
            rss[process_id] = kib
    total = 0
    seen: set[int] = set()
    stack = [pid]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        total += rss.get(current, 0)
        stack.extend(children.get(current, []))
    return total / 1024 if total else None


def process_rss_mb(pid: int) -> float | None:
    """Resident memory of a process tree in MiB, or ``None`` when it cannot be read.

    **The tree, not just the pid.** On Windows a virtual environment's ``python.exe`` is a
    small launcher that spawns the real interpreter as its child: measured here, the
    launcher's working set is 4.3 MiB while the interpreter doing the work is 25 MiB. A
    chart that sampled only the launcher would show a flat line that has nothing to do with
    the run. Summing the descendants is the memory the job actually holds.

    ``None`` is the honest answer for a process that has exited, a pid that is not ours
    to inspect, or a platform with no implementation here. A caller must not turn it into
    ``0.0``: a zero on a memory chart reads as "this process used nothing".
    """
    if pid <= 0:
        return None
    try:
        if sys.platform == "win32":
            children = _windows_children()
            total = 0.0
            seen: set[int] = set()
            stack = [pid]
            while stack:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                value = _windows_rss_mb(current)
                if value is not None:
                    total += value
                stack.extend(children.get(current, []))
            return total if total > 0 else None
        if sys.platform.startswith("linux"):
            total = 0.0
            seen = set()
            stack = [pid]
            while stack:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                value = _linux_rss_mb(current)
                if value is not None:
                    total += value
                stack.extend(_linux_children(current))
            return total if total > 0 else None
        return _ps_tree_rss_mb(pid)
    except Exception:
        return None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def failure_message(run: RunResult, report: dict[str, Any] | None) -> str:
    """What to show for a run that did not succeed, from the report or the child's words."""
    if isinstance(report, dict):
        error = report.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
    lines = [line.strip() for line in run.warnings if line.strip()]
    if lines:
        return "\n".join(lines)
    return f"the CLI exited with code {run.exit_code}"


def _progress_payload(job: Job, progress: Progress) -> dict[str, Any]:
    elapsed = progress.elapsed_seconds
    throughput = progress.records / elapsed if elapsed > 0 and progress.records > 0 else None
    fraction: float | None = None
    eta_seconds: float | None = None
    if job.total is not None and job.total > 0:
        fraction = min(1.0, max(0.0, progress.records / job.total))
        if progress.records > 0 and elapsed > 0:
            remaining = max(0, job.total - progress.records)
            eta_seconds = remaining * elapsed / progress.records
    return {
        "records": progress.records,
        "rows": progress.rows,
        "rejected": progress.rejected,
        "elapsed_seconds": elapsed,
        "part": progress.part,
        "total": job.total,
        "fraction": fraction,
        "throughput": throughput,
        "eta_seconds": eta_seconds,
        "eta_text": format_eta(elapsed, progress.records, job.total),
    }


class Job:
    """One CLI invocation and everything observed about it."""

    def __init__(
        self,
        job_id: str,
        kind: str,
        args: list[str],
        *,
        total: int | None = None,
        report_path: Path | None = None,
        temp_paths: tuple[Path, ...] = (),
        on_finish: Callable[[Job], None] | None = None,
        label: str = "",
        meta: dict[str, Any] | None = None,
    ) -> None:
        self.id = job_id
        self.kind = kind
        self.args = list(args)
        self.label = label
        self.total = total
        self.report_path = report_path
        self.temp_paths = list(temp_paths)
        self.on_finish = on_finish
        self.meta: dict[str, Any] = dict(meta or {})
        self.created_at = time.time()
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.process: CliProcess | None = None
        self.state: RunState = RunState.IDLE
        self.progress: Progress | None = None
        self.result: RunResult | None = None
        self.summary: dict[str, Any] | None = None
        self.report: dict[str, Any] | None = None
        self.error: str | None = None
        self.logs: deque[dict[str, Any]] = deque(maxlen=MAX_LOG_LINES)
        self.mem: deque[dict[str, Any]] = deque(maxlen=MAX_MEMORY_SAMPLES)
        self.events: list[dict[str, Any]] = []
        self.stop_sampler = threading.Event()
        self._seq = 0
        self._done = False
        self._cond = threading.Condition()

    # -- events ------------------------------------------------------------

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        with self._cond:
            self._seq += 1
            self.events.append(
                {"seq": self._seq, "type": event_type, "data": data, "ts": time.time()}
            )
            self._cond.notify_all()

    def finish_event(self, data: dict[str, Any]) -> None:
        """Append the terminal ``done`` event and mark the job finished, atomically."""
        with self._cond:
            self._done = True
            self._seq += 1
            self.events.append({"seq": self._seq, "type": "done", "data": data, "ts": time.time()})
            self._cond.notify_all()

    @property
    def is_done(self) -> bool:
        return self._done

    def wait_events(self, after: int, timeout: float) -> list[dict[str, Any]]:
        """Events with ``seq > after``, waiting up to ``timeout`` for one to arrive."""
        with self._cond:
            if not self._done and not any(event["seq"] > after for event in self.events):
                self._cond.wait(timeout)
            return [event for event in self.events if event["seq"] > after]

    # -- snapshot ----------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        with self._cond:
            progress = self.progress
            now = time.time()
            elapsed = 0.0
            if progress is not None:
                elapsed = progress.elapsed_seconds
            elif self.started_at is not None:
                elapsed = max(0.0, (self.finished_at or now) - self.started_at)
            records = progress.records if progress is not None else 0
            throughput = records / elapsed if elapsed > 0 and records > 0 else None
            fraction: float | None = None
            eta_seconds: float | None = None
            if self.total is not None and self.total > 0:
                fraction = min(1.0, max(0.0, records / self.total))
                if records > 0 and elapsed > 0:
                    eta_seconds = max(0, self.total - records) * elapsed / records
            result = self.result
            return {
                "id": self.id,
                "kind": self.kind,
                "label": self.label,
                "state": self.state.value,
                "active": not self._done,
                "created_at": self.created_at,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "total": self.total,
                "progress": None if progress is None else _progress_payload(self, progress),
                "throughput": throughput,
                "fraction": fraction,
                "eta_seconds": eta_seconds,
                "elapsed_seconds": elapsed,
                "logs": list(self.logs)[-200:],
                "mem": list(self.mem),
                "result": self.summary,
                "report": self.report,
                "error": self.error,
                "exit_code": None if result is None else result.exit_code,
                "killed": bool(result is not None and result.killed),
                "ok": bool(result is not None and result.ok),
                "meta": dict(self.meta),
                "report_path": None if self.report_path is None else str(self.report_path),
            }


class JobManager:
    """Starts CLI jobs, keeps their event logs, and stops them on request."""

    def __init__(
        self,
        *,
        max_jobs: int = DEFAULT_MAX_JOBS,
        memory_interval: float = MEMORY_SAMPLE_SECONDS,
    ) -> None:
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._max_jobs = max_jobs
        self._memory_interval = memory_interval

    # -- starting ----------------------------------------------------------

    def start(
        self,
        kind: str,
        args: list[str],
        *,
        total: int | None = None,
        report_path: Path | None = None,
        temp_paths: tuple[Path, ...] = (),
        on_finish: Callable[[Job], None] | None = None,
        label: str = "",
        meta: dict[str, Any] | None = None,
        report_from_stdout: bool = False,
    ) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(
            job_id,
            kind,
            args,
            total=total,
            report_path=report_path,
            temp_paths=temp_paths,
            on_finish=on_finish,
            label=label,
            meta=meta,
        )

        def on_progress(progress: Progress) -> None:
            job.progress = progress
            job.emit("progress", _progress_payload(job, progress))

        def on_stderr(line: str) -> None:
            entry = {"line": line, "stream": "stderr", "ts": time.time()}
            job.logs.append(entry)
            job.emit("log", entry)

        def on_finished(run: RunResult) -> None:
            self._finish(job, run, report_from_stdout=report_from_stdout)

        process = CliProcess(
            args,
            on_progress=on_progress,
            on_stderr=on_stderr,
            on_finished=on_finished,
        )
        job.process = process
        job.started_at = time.time()

        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            self._prune_locked()

        try:
            process.start()
        except OSError as exc:
            job.error = str(exc)
            self._finish(
                job,
                RunResult(exit_code=1, stderr_lines=[str(exc)]),
                report_from_stdout=report_from_stdout,
            )
            return job

        job.state = process.state
        job.emit("state", {"state": job.state.value})
        sampler = threading.Thread(
            target=self._sample_memory,
            args=(job,),
            name=f"gigaxml-web-mem-{job.id}",
            daemon=True,
        )
        sampler.start()
        return job

    def _prune_locked(self) -> None:
        while len(self._order) > self._max_jobs:
            oldest = self._order[0]
            job = self._jobs.get(oldest)
            if job is not None and job.state.is_active:
                break
            self._order.pop(0)
            self._jobs.pop(oldest, None)

    def _sample_memory(self, job: Job) -> None:
        while True:
            if job.is_done:
                return
            process = job.process
            pid = None if process is None else process.pid
            if pid is not None:
                rss = process_rss_mb(pid)
                if rss is not None:
                    sample = {
                        "t": round(time.time() - (job.started_at or time.time()), 3),
                        "rss_mb": round(rss, 2),
                    }
                    job.mem.append(sample)
                    job.emit("mem", sample)
            if job.stop_sampler.wait(self._memory_interval):
                return

    def _finish(self, job: Job, run: RunResult, *, report_from_stdout: bool) -> None:
        job.result = run
        job.finished_at = time.time()
        process = job.process
        job.state = process.state if process is not None else RunState.FAILED
        job.summary = run.summary if isinstance(run.summary, dict) else None
        if report_from_stdout:
            parsed = parse_report(job.summary)
            job.report = parsed.to_dict() if parsed is not None else job.summary
        elif job.report_path is not None and job.report_path.is_file():
            job.report = _read_json(job.report_path)
        if run.ok or job.state is RunState.CANCELLED:
            job.error = None
        else:
            job.error = failure_message(run, job.report)
        job.stop_sampler.set()
        if job.on_finish is not None:
            try:
                job.on_finish(job)
            except Exception:
                traceback.print_exc()
        report = job.report if isinstance(job.report, dict) else {}
        elapsed = report.get("elapsed_seconds")
        if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool):
            elapsed = max(0.0, job.finished_at - (job.started_at or job.finished_at))
        peak = report.get("peak_rss_mb")
        job.finish_event(
            {
                "state": job.state.value,
                "exit_code": run.exit_code,
                "killed": run.killed,
                "ok": run.ok,
                "error": job.error,
                "elapsed_seconds": elapsed,
                "peak_rss_mb": peak if isinstance(peak, (int, float)) else None,
                "meta": dict(job.meta),
            }
        )

    # -- reading -----------------------------------------------------------

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = [self._jobs[job_id] for job_id in reversed(self._order) if job_id in self._jobs]
        return [job.snapshot() for job in jobs]

    def active(self) -> list[Job]:
        with self._lock:
            jobs = [self._jobs[job_id] for job_id in self._order if job_id in self._jobs]
        return [job for job in jobs if not job.is_done]

    # -- stopping ----------------------------------------------------------

    def stop(self, job_id: str) -> Job:
        job = self.get(job_id)
        process = job.process
        if process is None or job.is_done or not process.state.is_active:
            return job
        job.state = RunState.CANCELLING
        job.emit("state", {"state": job.state.value})
        process.kill()
        return job

    def shutdown(self) -> None:
        for job in self.active():
            process = job.process
            if process is None:
                continue
            try:
                process.kill()
            except Exception:
                traceback.print_exc()
