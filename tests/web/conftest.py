"""Fixtures for the web workbench tests: a real server on a loopback port and a small client."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from gigaxml.web.server import Workbench, WorkbenchHTTPServer, create_server

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures"
TOKEN = "test-token-123"


class ApiClient:
    """A tiny stdlib client for the workbench API, including the SSE stream."""

    def __init__(self, base_url: str, token: str = TOKEN) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        token: str | None = TOKEN,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        url = self.base_url + path
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token is not None:
            request.add_header("X-GigaXML-Token", token)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
                return response.status, json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = {"raw": raw.decode("utf-8", "replace")}
            return exc.code, payload

    def get(
        self, path: str, *, token: str | None = TOKEN, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, Any]]:
        return self.request("GET", path, token=token, headers=headers)

    def post(
        self,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        token: str | None = TOKEN,
    ) -> tuple[int, dict[str, Any]]:
        return self.request("POST", path, body or {}, token=token)

    def raw_get(self, path: str, *, token: str | None = TOKEN) -> tuple[int, bytes, dict[str, str]]:
        url = self.base_url + path
        request = urllib.request.Request(url, method="GET")
        if token is not None:
            request.add_header("X-GigaXML-Token", token)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, response.read(), dict(response.headers.items())
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers.items())

    def stream(
        self,
        job_id: str,
        *,
        token: str | None = TOKEN,
        after: int | None = None,
        timeout: float = 30.0,
    ) -> list[tuple[str, dict[str, Any]]]:
        url = f"{self.base_url}/api/jobs/{job_id}/stream"
        params: list[str] = []
        if token is not None:
            params.append(f"token={token}")
        if after is not None:
            params.append(f"after={after}")
        if params:
            url += "?" + "&".join(params)
        events: list[tuple[str, dict[str, Any]]] = []
        with urllib.request.urlopen(url, timeout=timeout) as response:
            event_type: str | None = None
            data_lines: list[str] = []
            for raw in response:
                line = raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("event:"):
                    event_type = line[len("event:") :].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:") :].strip())
                elif line == "":
                    if event_type is not None:
                        payload = json.loads("\n".join(data_lines)) if data_lines else {}
                        events.append((event_type, payload))
                        if event_type == "done":
                            break
                    event_type = None
                    data_lines = []
        return events

    def wait_job(self, job_id: str, *, timeout: float = 30.0) -> dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, snapshot = self.get(f"/api/jobs/{job_id}")
            assert status == 200, snapshot
            if not snapshot["active"]:
                return snapshot
            time.sleep(0.05)
        raise AssertionError(f"job {job_id} did not finish in {timeout}s")


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        "<!doctype html><title>GigaXML</title><div id=root></div>"
        "<script src=/assets/app.js></script>",
        encoding="utf-8",
    )
    (root / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")
    return root


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def server(
    state_dir: Path, static_dir: Path
) -> Iterator[tuple[WorkbenchHTTPServer, Workbench, ApiClient]]:
    httpd, workbench = create_server(
        "127.0.0.1",
        0,
        state_dir=state_dir,
        static_dir=static_dir,
        token=TOKEN,
    )
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    host, port = httpd.server_address[:2]
    client = ApiClient(f"http://{host}:{port}", TOKEN)
    try:
        yield httpd, workbench, client
    finally:
        workbench.jobs.shutdown()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.fixture
def client(server: tuple[WorkbenchHTTPServer, Workbench, ApiClient]) -> ApiClient:
    return server[2]


@pytest.fixture
def workbench(server: tuple[WorkbenchHTTPServer, Workbench, ApiClient]) -> Workbench:
    return server[1]


def product_config() -> dict[str, Any]:
    """A config that extracts the two products in ``tiny.xml``."""
    return {
        "record": "/catalog/products/product",
        "fields": {
            "id": {"path": "@id"},
            "name": {"path": "name"},
            "price": {"path": "price", "type": "decimal"},
        },
    }


def write_big_xml(path: Path, count: int = 50_000) -> Path:
    """A document large enough that a batch-size-1 extraction can be stopped mid-run."""
    with path.open("w", encoding="utf-8") as handle:
        handle.write("<root>\n")
        for index in range(count):
            handle.write(
                f'<item id="{index}"><name>name {index}</name><qty>{index % 7}</qty></item>\n'
            )
        handle.write("</root>\n")
    return path
