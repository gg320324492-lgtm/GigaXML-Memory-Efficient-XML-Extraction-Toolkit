"""The GigaXML web workbench server: stdlib HTTP, JSON API, SSE, static files.

**Standard library only in the HTTP layer.** :class:`WorkbenchHTTPServer` is a
``ThreadingHTTPServer``; routing, JSON encoding, token checking, static files and the
server-sent-events stream are all written against ``http.server``, ``json`` and ``hmac``.
There is no web framework to install and nothing to keep in step with one.

**The process never parses a document.** Opening a document stats it; inspecting,
sampling and extracting run the CLI as a child process through
:class:`gigaxml.workbench.cli_process.CliProcess`; a preview is read back from the CSV the CLI
wrote; history is read from the CLI's own ``run-report.json``. The only files this module
opens are the frontend's static files, the state stores and the CLI's outputs.

**Every ``/api`` request carries the token.** The token is generated at startup (or taken
from ``GIGAXML_WEB_TOKEN``) and printed in the URL the server tells the user to open. The
browser sends it as ``X-GigaXML-Token`` on ordinary requests and as ``?token=`` on the
event stream, because ``EventSource`` cannot set headers. The UI itself never displays the
host or the token.

**The server binds the loopback interface by default.** ``--host`` / ``GIGAXML_HOST`` can
override it, and the token still gates every API call.
"""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import secrets
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from gigaxml import __version__
from gigaxml.inspection.candidate_config import infer_type_from_values
from gigaxml.web.jobs import Job, JobManager, failure_message
from gigaxml.web.workspace import (
    ApiError,
    ConfigValidationError,
    Workspace,
    config_from_candidate,
    make_temp_config,
    make_temp_dir,
    parse_config_text,
    remove_temp_dir,
    remove_temp_file,
    render_candidate_config,
    render_config_yaml,
)
from gigaxml.workbench.cli_process import run_to_completion
from gigaxml.workbench.sampling import read_rejected, read_table
from gigaxml.workbench.settings import FORMATS, ON_ERROR

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "MAX_BODY_BYTES",
    "Workbench",
    "WorkbenchHTTPServer",
    "create_server",
    "default_static_dir",
    "main",
]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

#: How many records the bounded sample reads when the workbench infers field types.
#: Matches the desktop's ``TYPE_SAMPLE_ROWS`` so the two surfaces type a candidate alike.
TYPE_SAMPLE_ROWS = 200

#: The largest JSON request body accepted. Configs and candidate objects are small; a
#: body past this is a mistake or an attack, not a request this API serves.
MAX_BODY_BYTES = 4 * 1024 * 1024

#: How long an SSE connection waits for a new event before writing a keepalive comment.
STREAM_WAIT_SECONDS = 15.0

#: How many records a preview may ask for. A preview is a look at the front of a document,
#: not a run; a larger number belongs in the export page.
MAX_SAMPLE_LIMIT = 1000


def default_static_dir() -> Path:
    """Where the built frontend lives.

    ``GIGAXML_WEB_STATIC`` wins; otherwise the checkout's ``web/static/dist`` (this file is
    ``src/gigaxml/web/server.py``, so the repository root is four parents up); otherwise a
    ``static`` directory beside this module for an installed package.
    """
    override = os.environ.get("GIGAXML_WEB_STATIC")
    if override:
        return Path(override)
    checkout = Path(__file__).resolve().parents[3] / "web" / "static" / "dist"
    if checkout.is_dir():
        return checkout
    return Path(__file__).resolve().parent / "static"


def _strict_bool(body: dict[str, Any], key: str, default: bool = False) -> bool:
    """Read a JSON boolean without Python's truthiness coercing strings to True."""
    if key not in body:
        return default
    value = body[key]
    if type(value) is not bool:
        raise ApiError(400, f"{key} must be true or false")
    return value


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


class Workbench:
    """The API behind the HTTP handler, independent of sockets so it can be tested directly."""

    def __init__(
        self,
        *,
        state_dir: Path | str | None = None,
        static_dir: Path | str | None = None,
        token: str | None = None,
        jobs: JobManager | None = None,
    ) -> None:
        self.workspace = Workspace(state_dir)
        self.jobs = jobs or JobManager()
        self.token = token or secrets.token_urlsafe(24)
        self.static_dir = Path(static_dir) if static_dir is not None else default_static_dir()
        self._run_configs: dict[str, str] = {}

    # -- state -------------------------------------------------------------

    def state_payload(self) -> dict[str, Any]:
        payload = self.workspace.state()
        history = payload.get("history")
        if isinstance(history, list):
            for entry in history:
                if isinstance(entry, dict):
                    text = self._run_configs.get(str(entry.get("directory", "")))
                    if text is not None:
                        entry["config_text"] = text
        return payload

    # -- API dispatch ------------------------------------------------------

    def handle_api(
        self, method: str, path: str, body: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        if method == "GET":
            if path == "/api/state":
                return 200, self.state_payload()
            if path == "/api/settings":
                return 200, {"settings": self.workspace.get_settings()}
            if path == "/api/jobs":
                return 200, {"jobs": self.jobs.list()}
            if path.startswith("/api/jobs/"):
                job_id = path[len("/api/jobs/") :]
                if not job_id or "/" in job_id:
                    raise ApiError(404, "not found")
                try:
                    job = self.jobs.get(job_id)
                except KeyError as exc:
                    raise ApiError(404, "job not found") from exc
                return 200, job.snapshot()
            raise ApiError(404, "not found")

        if method == "POST":
            if path == "/api/open":
                return 200, self.workspace.open_document(body.get("path"))
            if path == "/api/recent/remove":
                self.workspace.remove_recent(body.get("path"))
                return 200, {"ok": True}
            if path == "/api/inspect":
                return 200, self.start_inspect(body)
            if path == "/api/configs/generate":
                return 200, self.generate_config(body)
            if path == "/api/configs/validate":
                return 200, self.validate_config(body)
            if path == "/api/configs/parse":
                return 200, self.parse_config(body)
            if path == "/api/configs":
                return 200, self.workspace.save_config(body.get("name"), body.get("config"))
            if path == "/api/configs/load":
                return 200, self.workspace.load_config(body.get("name"))
            if path == "/api/configs/delete":
                return 200, self.workspace.delete_config(body.get("name"))
            if path == "/api/settings":
                return 200, {"settings": self.workspace.update_settings(body)}
            if path == "/api/sample":
                return 200, self.sample(body)
            if path == "/api/extract":
                return 200, self.start_extract(body)
            if path == "/api/jobs/stop":
                return 200, self.stop_job(body)
            if path == "/api/history/report":
                return 200, self.workspace.history_report(body.get("directory"))
            if path == "/api/history/config":
                return 200, self.history_config(body)
            if path == "/api/history/forget":
                return 200, self.workspace.forget_history(body.get("directory"))
            raise ApiError(404, "not found")

        raise ApiError(405, "method not allowed")

    # -- documents ---------------------------------------------------------

    def start_inspect(self, body: dict[str, Any]) -> dict[str, Any]:
        path = self.workspace.validate_document(body.get("path"))
        self.workspace.recent.add(path)
        args = ["inspect", str(path), "--json"]
        job = self.jobs.start(
            "inspect",
            args,
            report_from_stdout=True,
            label=f"inspect {path.name}",
            meta={"source": str(path), "name": path.name},
        )
        return {"job_id": job.id, "kind": "inspect", "source": str(path)}

    def generate_config(self, body: dict[str, Any]) -> dict[str, Any]:
        candidate = body.get("candidate")
        paths = body.get("paths")
        infer_types = _strict_bool(body, "infer_types")
        try:
            config, warnings = config_from_candidate(candidate, paths=paths)
            yaml_text = render_candidate_config(candidate, paths=paths)
            if infer_types:
                source = body.get("source")
                if not isinstance(source, str) or not source.strip():
                    raise ApiError(400, "source is required when infer_types is true")
                source_path = self.workspace.validate_document(source)
                config = self._infer_config_types(source_path, config)
                yaml_text = render_config_yaml(config)
        except ConfigValidationError as exc:
            raise ApiError(400, str(exc)) from exc
        return {"config": config, "yaml": yaml_text, "warnings": warnings}

    def _infer_config_types(self, source: Path, config: dict[str, object]) -> dict[str, object]:
        """Type each field from a bounded sample of the open document.

        The same two steps the desktop runs: ``sample -n 200`` on the generated config,
        then the shared :func:`infer_type_from_values` over the sampled columns. Off by
        default, so a caller that does not ask gets the lossless all-string config it
        always did.
        """
        fields = config.get("fields")
        if not isinstance(fields, dict):
            return config
        yaml_text = render_config_yaml(config)
        temp_config = make_temp_config(yaml_text)
        run_dir = make_temp_dir()
        output = run_dir / "sample.csv"
        report_path = run_dir / "run-report.json"
        args = [
            "sample",
            str(source),
            "-c",
            str(temp_config),
            "-n",
            str(TYPE_SAMPLE_ROWS),
            "-o",
            str(output),
            "--report",
            str(report_path),
        ]
        try:
            result = run_to_completion(args)
            report = _read_json(report_path)
            if not result.ok:
                raise ApiError(400, failure_message(result, report))
            if not output.is_file():
                return config
            headers, rows = read_table(output)
            by_column = {
                header: [row[index] for row in rows if index < len(row)]
                for index, header in enumerate(headers)
            }
            updated: dict[str, object] = dict(config)
            new_fields: dict[str, object] = {}
            for name, definition in fields.items():
                if isinstance(definition, dict):
                    entry = dict(definition)
                    values = by_column.get(name)
                    if values is not None:
                        entry["type"] = infer_type_from_values(values)[0]
                    new_fields[name] = entry
                else:
                    new_fields[name] = definition
            updated["fields"] = new_fields
            return self.workspace.validate_config(updated)
        finally:
            remove_temp_file(temp_config)
            remove_temp_dir(run_dir)

    def validate_config(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            config = self.workspace.validate_config(body.get("config"))
        except ApiError as exc:
            return {"ok": False, "error": exc.message}
        return {"ok": True, "config": config, "yaml": render_config_yaml(config)}

    def parse_config(self, body: dict[str, Any]) -> dict[str, Any]:
        text = body.get("text")
        if not isinstance(text, str):
            return {"ok": False, "error": "text is required"}
        try:
            config = parse_config_text(text)
        except ConfigValidationError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "config": config, "yaml": render_config_yaml(config)}

    # -- preview -----------------------------------------------------------

    def sample(self, body: dict[str, Any]) -> dict[str, Any]:
        source = self.workspace.validate_document(body.get("source"))
        self.workspace.recent.add(source)
        config = self.workspace.validate_config(body.get("config"))
        limit = body.get("limit", 20)
        if type(limit) is not int or not 1 <= limit <= MAX_SAMPLE_LIMIT:
            raise ApiError(400, f"limit must be an integer from 1 to {MAX_SAMPLE_LIMIT}")
        yaml_text = render_config_yaml(config)
        temp_config = make_temp_config(yaml_text)
        run_dir = make_temp_dir()
        output = run_dir / "sample.csv"
        report_path = run_dir / "run-report.json"
        args = [
            "sample",
            str(source),
            "-c",
            str(temp_config),
            "-n",
            str(limit),
            "-o",
            str(output),
            "--report",
            str(report_path),
        ]
        try:
            result = run_to_completion(args)
            report = _read_json(report_path)
            if not result.ok:
                raise ApiError(400, failure_message(result, report))
            headers, rows = read_table(output)
            rejected_path = report.get("rejected_path") if isinstance(report, dict) else None
            rejected_rows = read_rejected(rejected_path if isinstance(rejected_path, str) else None)
            summary = result.summary if isinstance(result.summary, dict) else {}
            return {
                "headers": list(headers),
                "rows": [list(row) for row in rows],
                "written": summary.get("written", len(rows)),
                "requested": limit,
                "rejected": summary.get("rejected", 0),
                "rejected_rows": [dict(entry) for entry in rejected_rows],
                "note": summary.get("note", ""),
                "short_of_request": bool(summary.get("short_of_request", False)),
                "document_exhausted": bool(summary.get("document_exhausted", False)),
                "elapsed_seconds": (
                    report.get("elapsed_seconds") if isinstance(report, dict) else None
                ),
                "report": report,
            }
        finally:
            remove_temp_file(temp_config)
            remove_temp_dir(run_dir)

    # -- extraction --------------------------------------------------------

    def start_extract(self, body: dict[str, Any]) -> dict[str, Any]:
        source = self.workspace.validate_document(body.get("source"))
        self.workspace.recent.add(source)
        config = self.workspace.validate_config(body.get("config"))

        on_error = body.get("on_error")
        if on_error is not None:
            if on_error not in ON_ERROR:
                raise ApiError(400, f"on_error must be one of {', '.join(ON_ERROR)}")
            config["on_error"] = on_error

        settings = self.workspace.get_settings()
        output_format = body.get("format") or settings.get("format") or "csv"
        if output_format not in FORMATS:
            raise ApiError(400, f"format must be one of {', '.join(FORMATS)}")

        batch_size = body.get("batch_size")
        if batch_size is None:
            batch_size = settings.get("batch_size", 1000)
        if type(batch_size) is not int or not 1 <= batch_size <= 10_000_000:
            raise ApiError(400, "batch_size must be an integer from 1 to 10000000")

        checkpoint_every = body.get("checkpoint_every")
        if checkpoint_every is not None and (
            type(checkpoint_every) is not int or checkpoint_every < 1
        ):
            raise ApiError(400, "checkpoint_every must be a positive integer")
        resume = _strict_bool(body, "resume")
        if resume and checkpoint_every is None:
            raise ApiError(400, "--resume needs --checkpoint-every too")

        checkpointing = checkpoint_every is not None
        output_name = self.workspace.output_name(
            body.get("output_name"), source, output_format, checkpointing=checkpointing
        )
        out_dir = self.workspace.validate_out_dir(body.get("out_dir"))
        output = out_dir / output_name
        # The CLI's own placement rule: a checkpointed run's report lives inside its parts
        # directory, which is what `JobHistory.scan` looks in for a run that was stopped
        # before it could write one (the manifest is there). A single-file run keeps its
        # report beside the output.
        report_path = (output if checkpointing else out_dir) / "run-report.json"

        total = body.get("total")
        if type(total) is not int or total <= 0:
            total = None

        yaml_text = render_config_yaml(config)
        temp_config = make_temp_config(yaml_text)
        args = [
            "extract",
            str(source),
            "-c",
            str(temp_config),
            "-o",
            str(output),
            "--format",
            output_format,
            "--progress",
            "--report",
            str(report_path),
            "--batch-size",
            str(batch_size),
        ]
        if checkpointing:
            args += ["--checkpoint-every", str(checkpoint_every)]
        if resume:
            args.append("--resume")

        meta: dict[str, Any] = {
            "source": str(source),
            "output": str(output),
            "out_dir": str(out_dir),
            "report_path": str(report_path),
            "format": output_format,
            "batch_size": batch_size,
            "checkpointing": checkpointing,
            "checkpoint_every": checkpoint_every,
            "resume": resume,
            "on_error": config.get("on_error", "abort"),
        }

        def on_finish(_job: Job) -> None:
            try:
                self.workspace.note_history(output, checkpointing=checkpointing, config=temp_config)
            finally:
                remove_temp_file(temp_config)

        job = self.jobs.start(
            "extract",
            args,
            total=total,
            report_path=report_path,
            temp_paths=(temp_config,),
            on_finish=on_finish,
            label=f"extract {source.name}",
            meta=meta,
        )
        history_directory = output if checkpointing else out_dir
        self._run_configs[str(history_directory)] = yaml_text
        return {
            "job_id": job.id,
            "kind": "extract",
            "output": str(output),
            "report_path": str(report_path),
            "out_dir": str(out_dir),
            "format": output_format,
            "checkpointing": checkpointing,
        }

    def history_config(self, body: dict[str, Any]) -> dict[str, Any]:
        directory = body.get("directory")
        if not isinstance(directory, str) or not directory:
            raise ApiError(400, "a history directory is required")
        entry = next(
            (item for item in self.workspace.history_entries() if item["directory"] == directory),
            None,
        )
        if entry is None:
            raise ApiError(404, "that directory is not in the run history")
        text = self._run_configs.get(directory)
        config_path = entry.get("config_path")
        if text is None and isinstance(config_path, str) and Path(config_path).is_file():
            try:
                text = Path(config_path).read_text(encoding="utf-8")
            except OSError as exc:
                raise ApiError(404, f"could not read {config_path}: {exc}") from exc
        if text is None:
            raise ApiError(404, "the config for that run is not available")
        try:
            config = parse_config_text(text)
        except ConfigValidationError as exc:
            raise ApiError(400, str(exc)) from exc
        return {"text": text, "config": config}

    def stop_job(self, body: dict[str, Any]) -> dict[str, Any]:
        job_id = body.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            raise ApiError(400, "job_id is required")
        try:
            job = self.jobs.stop(job_id)
        except KeyError as exc:
            raise ApiError(404, "job not found") from exc
        return job.snapshot()


class WorkbenchHTTPServer(ThreadingHTTPServer):
    """The HTTP server, carrying the :class:`Workbench` every handler talks to."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], workbench: Workbench) -> None:
        self.workbench = workbench
        super().__init__(address, WorkbenchHandler)


class WorkbenchHandler(BaseHTTPRequestHandler):
    """One request: static file, JSON API call, or SSE stream."""

    server_version = f"GigaXMLWeb/{__version__}"
    server: WorkbenchHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        """Quiet by default: the browser's polling would otherwise fill the terminal."""

    # -- responses ---------------------------------------------------------

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        cache_control: str = "no-store",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _send_text(
        self, status: int, text: str, content_type: str = "text/plain; charset=utf-8"
    ) -> None:
        self._send_bytes(status, text.encode("utf-8"), content_type)

    # -- auth --------------------------------------------------------------

    def _authorized(self, query: dict[str, list[str]]) -> bool:
        provided = self.headers.get("X-GigaXML-Token")
        if not provided:
            values = query.get("token")
            provided = values[0] if values else None
        if not provided:
            return False
        try:
            candidate = provided.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return hmac.compare_digest(candidate, self.server.workbench.token.encode("utf-8"))

    # -- HTTP verbs --------------------------------------------------------

    def do_GET(self) -> None:
        split = urlsplit(self.path)
        path = unquote(split.path)
        query = parse_qs(split.query)
        if path.startswith("/api/"):
            if not self._authorized(query):
                self._send_json(401, {"error": "unauthorized"})
                return
            stream_prefix = "/api/jobs/"
            if path.startswith(stream_prefix) and path.endswith("/stream"):
                job_id = path[len(stream_prefix) : -len("/stream")]
                if not job_id or "/" in job_id:
                    self._send_json(404, {"error": "not found"})
                    return
                self._serve_stream(job_id, query)
                return
            self._dispatch("GET", path, {})
            return
        self._serve_static(path)

    def _method_not_allowed(self) -> None:
        self._send_json(405, {"error": "method not allowed"})

    def do_PUT(self) -> None:
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        self._method_not_allowed()

    def do_OPTIONS(self) -> None:
        self._method_not_allowed()

    def do_POST(self) -> None:
        split = urlsplit(self.path)
        path = unquote(split.path)
        query = parse_qs(split.query)
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "not found"})
            return
        if not self._authorized(query):
            self._send_json(401, {"error": "unauthorized"})
            return
        try:
            body = self._read_body()
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message})
            return
        self._dispatch("POST", path, body)

    def _read_body(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ApiError(400, "invalid Content-Length") from exc
        if length < 0:
            raise ApiError(400, "invalid Content-Length")
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "request body too large")
        if length == 0:
            return {}
        data = self.rfile.read(length)
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, f"invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise ApiError(400, "request body must be a JSON object")
        return payload

    def _dispatch(self, method: str, path: str, body: dict[str, Any]) -> None:
        try:
            status, payload = self.server.workbench.handle_api(method, path, body)
        except ApiError as exc:
            self._send_json(exc.status, {"error": exc.message})
        except Exception as exc:
            traceback.print_exc()
            self._send_json(500, {"error": f"internal error: {exc}"})
        else:
            self._send_json(status, payload)

    # -- static files ------------------------------------------------------

    def _serve_static(self, path: str) -> None:
        root = self.server.workbench.static_dir
        index = root / "index.html"
        if path in ("/", "/index.html"):
            if not index.is_file():
                self._send_text(
                    503,
                    "The web workbench frontend is not built. Run `npm install && npm run build` "
                    "in web/static, then reload.",
                )
                return
            self._send_bytes(
                200, index.read_bytes(), "text/html; charset=utf-8", cache_control="no-cache"
            )
            return
        relative = path.lstrip("/")
        if not relative or "\x00" in relative:
            self._send_text(404, "not found")
            return
        try:
            target = (root / relative).resolve()
            root_resolved = root.resolve()
            is_file = target.is_file()
        except (OSError, ValueError):
            self._send_text(404, "not found")
            return
        if not target.is_relative_to(root_resolved) or not is_file:
            self._send_text(404, "not found")
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/json",
            "image/svg+xml",
        }:
            content_type = f"{content_type}; charset=utf-8"
        cache = (
            "public, max-age=31536000, immutable" if relative.startswith("assets/") else "no-cache"
        )
        self._send_bytes(200, target.read_bytes(), content_type, cache_control=cache)

    # -- server-sent events ------------------------------------------------

    def _serve_stream(self, job_id: str, query: dict[str, list[str]]) -> None:
        try:
            job = self.server.workbench.jobs.get(job_id)
        except KeyError:
            self._send_json(404, {"error": "job not found"})
            return
        after = 0
        raw_after = self.headers.get("Last-Event-ID") or (query.get("after") or [None])[0]
        if raw_after:
            try:
                after = max(0, int(raw_after))
            except ValueError:
                after = 0
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            while True:
                events = job.wait_events(after, timeout=STREAM_WAIT_SECONDS)
                if events:
                    for event in events:
                        payload = json.dumps(
                            event["data"], ensure_ascii=False, separators=(",", ":")
                        )
                        frame = f"id: {event['seq']}\nevent: {event['type']}\ndata: {payload}\n\n"
                        self.wfile.write(frame.encode("utf-8"))
                        after = event["seq"]
                    self.wfile.flush()
                    if any(event["type"] == "done" for event in events):
                        return
                    continue
                if job.is_done:
                    return
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    state_dir: Path | str | None = None,
    static_dir: Path | str | None = None,
    token: str | None = None,
) -> tuple[WorkbenchHTTPServer, Workbench]:
    """Build a bound server and its workbench. ``port=0`` asks the OS for a free port."""
    workbench = Workbench(state_dir=state_dir, static_dir=static_dir, token=token)
    server = WorkbenchHTTPServer((host, port), workbench)
    return server, workbench


def main(argv: list[str] | None = None) -> int:
    """Run the workbench until interrupted. Returns the process exit code."""
    parser = argparse.ArgumentParser(
        prog="gigaxml-web",
        description="GigaXML Web Workbench: a local web UI over the gigaxml CLI.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("GIGAXML_HOST", DEFAULT_HOST),
        help=f"Interface to bind (default {DEFAULT_HOST}; GIGAXML_HOST overrides).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("GIGAXML_WEB_PORT", str(DEFAULT_PORT))),
        help=f"Port to bind (default {DEFAULT_PORT}; GIGAXML_WEB_PORT overrides).",
    )
    parser.add_argument(
        "--state-dir",
        default=os.environ.get("GIGAXML_GUI_STATE_DIR") or None,
        help="Directory for recent files, configs, settings and history.",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("GIGAXML_WEB_TOKEN") or None,
        help="API token (default: a fresh random token; GIGAXML_WEB_TOKEN overrides).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the workbench in the default browser after starting.",
    )
    args = parser.parse_args(argv)

    server, workbench = create_server(
        args.host,
        args.port,
        state_dir=args.state_dir,
        token=args.token,
    )
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/?token={workbench.token}"
    print("GigaXML Web Workbench", flush=True)
    print(f"  URL:   {url}", flush=True)
    print(f"  state: {workbench.workspace.state_dir}", flush=True)
    print("  stop:  Ctrl+C", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nstopping...", flush=True)
    finally:
        workbench.jobs.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
