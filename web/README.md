# GigaXML Web Workbench

A browser workbench for the same six steps as the desktop application: open a document,
analyse its structure, build the field list, preview a sample, export, and watch the run
(or continue one that stopped). The server is pure standard library; the frontend is a
Vite + React + TypeScript + Tailwind bundle under `web/static/`.

**The web process never parses your document.** Every inspect, sample and extract is a
CLI child process started through `gigaxml.gui.cli_process.CliProcess`, and the server
only reads what the CLI prints and writes. `tests/web/test_web_no_parsing.py` walks the
AST of every module under `src/gigaxml/web/` and fails if a parser, the CLI module or the
config loader is reachable from one.

## Running it

```bash
pip install -e ".[gui,parquet,xsd,pretty]"
python -m gigaxml.web.server
```

The server binds `127.0.0.1:8765`, mints a random token for the session and prints the
URL to open, token included. Every `/api/*` call must carry that token in the
`X-GigaXML-Token` header or the `token` query parameter; static files are served without
it. The token is never shown inside the interface.

| Option | Environment variable | Default |
|---|---|---|
| `--host` | `GIGAXML_HOST` | `127.0.0.1` |
| `--port` | `GIGAXML_WEB_PORT` | `8765` |
| `--state-dir` | `GIGAXML_GUI_STATE_DIR` | the desktop application's state directory |
| `--token` | `GIGAXML_WEB_TOKEN` | a random token per start |
| `--open` | — | open the URL in the default browser |

`--state-dir` points at the same directory the desktop application uses, so recent
files, saved configs, settings and job history are shared between the two. The workbench
writes `recent_files.json`, `settings.json` and `job_history.json` there, and nothing
else.

## Building the frontend

The built bundle is committed under `web/static/dist/`, so running the server needs no
Node toolchain. After changing anything under `web/static/src/`:

```bash
cd web/static
npm install
npm run build
```

For live editing, `npm run dev` starts Vite on `http://127.0.0.1:5173` and proxies
`/api` to `http://127.0.0.1:8765`; run the server with a fixed token
(`--token devtoken`) and open `http://127.0.0.1:5173/?token=devtoken`.

## Layout

| Path | What it is |
|---|---|
| `src/gigaxml/web/server.py` | `ThreadingHTTPServer`, routing, token check, SSE, static files |
| `src/gigaxml/web/workspace.py` | State stores, config generation/validation, history, temp files |
| `src/gigaxml/web/jobs.py` | `JobManager` over `CliProcess`, event log for SSE, process-tree RSS |
| `web/static/src/` | React app: `pages/` for the six steps plus history, `store.tsx`, `i18n.ts` |
| `web/static/src/styles.css` | The C1 light product-narrative look, plus dark theme and live styles |
| `web/mockups/` | The static design explorations the interface was built from |
| `tests/web/` | Server, workspace and no-parsing tests over a real loopback server |

## API

All routes are JSON except the SSE stream. Errors are `{"error": {"code", "message"}}`
with a matching HTTP status.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/state` | Version, settings, recent files, saved configs, history |
| GET | `/api/settings` | Language and theme |
| POST | `/api/settings` | Save language and theme |
| POST | `/api/open` | Describe a document (size, modified time, recent list) |
| POST | `/api/recent/remove` | Drop one recent file |
| POST | `/api/inspect` | Start an `inspect` job; candidates arrive over SSE |
| POST | `/api/configs/generate` | Build a config from an inspect report candidate |
| POST | `/api/configs/validate` | Validate config text, return normalised YAML |
| POST | `/api/configs/parse` | Parse config text into a field list |
| POST | `/api/configs` | Save a named config |
| POST | `/api/configs/load` | Load a saved config |
| POST | `/api/configs/delete` | Delete a saved config |
| POST | `/api/sample` | Run `sample` to completion; rows, rejected rows, note |
| POST | `/api/extract` | Start an `extract` job |
| GET | `/api/jobs` | Active jobs |
| GET | `/api/jobs/<id>` | One job snapshot, report included once finished |
| GET | `/api/jobs/<id>/stream` | SSE: `state`, `progress`, `log`, `mem`, `done` |
| POST | `/api/jobs/stop` | Ask a running job to stop |
| POST | `/api/history/report` | Read a run report |
| POST | `/api/history/config` | Read the config a run used |
| POST | `/api/history/forget` | Remove one history entry |

Checkpointed runs write their report inside the parts directory
(`<out_dir>/<name>/run-report.json`), the same place the CLI and the desktop application
put it, so an interrupted run is found by `JobHistory.scan` and can be resumed from the
history page.

## Tests

```bash
pytest tests/web
```

The tests start a real server on a loopback port with a temporary state directory and
drive it over HTTP, including the SSE stream. `tests/web/test_web_no_parsing.py` is the
same guard the desktop application has: the web package must not reach a parser.
