# WS10 dual-UI and 8-tab product decision material

Status: **decision material only; no product changes**. Recommendation: **Option A --
keep both UIs and continue sharing the Qt-free workbench model**.

Status update (2026-12-29): **WS10-A completed and merged** — the shared Qt-free model
(including `i18n`) now lives in `gigaxml.workbench`; `gigaxml.web` no longer imports
`gigaxml.gui`, while the desktop package keeps compatibility shims. Commits `6228985`
(refactor) and `0ec025d` (architecture tests) are on `main` / `origin/main`; see
`docs/gigaxml-improvement-plan.md` §15.5. The branch `feat/ws10a-web-decouple-gui` was
merged into `main` and deleted in the 2026-12-29 cleanup (plan §16.1).

## Current code and test footprint

Counts are from this branch after UI-P1/P2/P3 (line counts include blank lines and
docstrings; frontend counts exclude `web/mockups` and the committed `dist` bundle).

| Area | Files | Lines | Tests |
|---|---:|---:|---:|
| Desktop GUI (`src/gigaxml/gui/`) | 44 Python | 12,879 | 42 files / 15,596 lines / 479 collected |
| Web Python (`src/gigaxml/web/`) | 5 Python | 1,949 | 6 files / 1,921 lines / 68 collected |
| Web frontend (`web/static/src/`) | 24 TS/TSX/CSS | 5,288 | -- |
| Committed web bundle (`web/static/dist/`) | static assets | 406 KiB | -- |

The desktop window has an exact 8-tab contract in
`tests/integration/test_gui_window.py:110-125`: Document, Structure, Fields, Preview,
Execute, Batch, History, Settings. Both UIs have parser-free guards:
`tests/integration/test_gui_no_parsing.py` and `tests/web/test_web_no_parsing.py`.
The web suite passed 68 tests in 5.58s on this branch; the desktop suite passed 479
tests across the GUI batches.

## Dependencies and packaging

- **Desktop:** optional extra `gui = ["PySide6>=6.6", "pytest-qt>=4.4"]`. The local
  venv's `PySide6` directory is 654 MiB. `packaging/gigaxml.spec` builds a PyInstaller
  onedir bundle (`gigaxml-gui`) including QtCore/QtGui/QtWidgets; the package workflow
  builds Windows, macOS and Linux desktop artifacts, and `packaging/gigaxml.iss` wraps
  the Windows bundle in an Inno Setup installer.
- **Web:** the HTTP server is standard library only (`ThreadingHTTPServer`, `json`,
  `hmac`, `http.server`); there is no Python web framework dependency. The frontend is
  React/Vite/Tailwind with a committed 406 KiB `dist` bundle; rebuilding it needs the
  Node toolchain in `web/static/package.json`. The server binds loopback by default and
  gates `/api` with a token.
- **Shared code:** `src/gigaxml/web/` imports nine modules from `gigaxml.gui`:
  `cli_process`, `progress`, `run_state`, `sampling`, `settings`, `document_info`,
  `job_history`, `recent_files`, `saved_configs` (plus `inspection.report`). These
  modules are Qt-free in practice, but they live under the `gigaxml.gui` package name.
  The GUI does not import `gigaxml.web`.

## Maintenance and risk comparison

| Option | What changes | Benefits | Risks / costs |
|---|---|---|---|
| **A. Keep dual UI + shared model** | No retirement; continue extracting shared Qt-free model out of `gigaxml.gui` | Lowest risk; preserves offline/local-file/drag-drop/desktop habits and the 8-tab contract; keeps both parser-free guards | Two UIs and PySide6 packaging remain; shared modules currently live under `gigaxml.gui`; need discipline to avoid drift |
| **B. Web-only, retire desktop** | Delete `src/gigaxml/gui/` UI, move shared modules, rewrite 479 desktop tests and the 8-tab contract, drop PySide6/desktop packaging | Removes ~12.9k GUI lines, 654 MiB PySide6 install and three desktop packaging jobs | Breaks offline/local-file/drag-drop/desktop habits; web needs a running local server/browser; shared modules must move out of `gigaxml.gui`; no usage data proving desktop is unused; high product and test risk |
| **C. Merge 8 tabs into fewer steps** | Rewrite navigation, tests and the 8-step narrative | No performance benefit; possibly simpler navigation | Breaks `test_gui_window.py` contract and the documented workflow; not a performance or maintenance win; not recommended |

## Recommendation

**Option A: keep both UIs and the shared model.** The desktop UI is the only offline,
native-file-dialog/drag-drop surface and has the larger test investment (479 tests);
the web UI is a lightweight stdlib server plus a 406 KiB static bundle and already
reuses the workbench model. Retiring the desktop would remove a 654 MiB dependency and
three packaging jobs, but the shared modules currently live under `gigaxml.gui`, the
8-tab contract is explicitly tested, and there is no usage data showing the desktop is
unused. Merging the 8 tabs has no performance benefit and would break the tested
workflow.

Recommended follow-ups (not part of this decision):

1. Move the Qt-free shared modules (`cli_process`, `progress`, `run_state`, `sampling`,
   `settings`, `document_info`, `job_history`, `recent_files`, `saved_configs`) into a
   neutral package so `gigaxml.web` does not import `gigaxml.gui`; keep both parser-free
   guards green.
2. Collect usage data (desktop launch counts, offline/local-file needs, installer
   downloads, package size) before revisiting Option B.
3. Keep the 8-tab contract and `Ctrl+1..8` shortcuts; do not merge tabs without a
   separate product decision and test rewrite.

> Status (2026-12-31): follow-up 1 was completed by WS10-A (`gigaxml.workbench`; see
> `docs/gigaxml-improvement-plan.md` §15.5); follow-up 2 was declined — the project keeps
> zero telemetry (plan §16 decision 1); follow-up 3 remains in force, and `Ctrl+1..8` is
> implemented in the desktop shell.

## Data limitations

No user telemetry or installer download data was available in this repository; the
comparison uses code size, test counts, dependency size and packaging configuration.
The 654 MiB PySide6 figure is the local venv install size; the 406 KiB web bundle is
the committed `dist` directory. Desktop test runtime varies by batch and machine load.
