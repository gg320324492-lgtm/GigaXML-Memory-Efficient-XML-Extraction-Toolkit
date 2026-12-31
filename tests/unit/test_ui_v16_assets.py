"""Regression gates for the v1.6 UI/UX fixes that live in static assets and tokens.

These checks are deliberately display-free: they pin the version carriers, the colour
tokens and the presence of the accessibility rules that the desktop and web workbenches
share, so a later edit cannot silently drop a contrast floor or reintroduce a hard-coded
version. Interactive behaviour is covered by ``tests/integration/test_gui_ui_v16.py``.
"""

from __future__ import annotations

import json
import pathlib
import re
import tomllib

from gigaxml import __version__
from gigaxml.gui.theme import DARK, LIGHT, stylesheet

REPO = pathlib.Path(__file__).resolve().parent.parent.parent
WEB = REPO / "web" / "static"
CSS = (WEB / "src" / "styles.css").read_text(encoding="utf-8")
I18N = (WEB / "src" / "i18n.ts").read_text(encoding="utf-8")


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    lighter = max(_luminance(foreground), _luminance(background))
    darker = min(_luminance(foreground), _luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def _css_var(block: str, name: str) -> str:
    match = re.search(rf"--{name}\s*:\s*([^;}}]+)", block)
    assert match is not None, name
    return match.group(1).strip()


def _light_block() -> str:
    start = CSS.index(":root{")
    end = CSS.index("}", start)
    return CSS[start:end]


def _dark_block() -> str:
    start = CSS.index('html[data-theme="dark"]{')
    end = CSS.index("}", start)
    return CSS[start:end]


def test_every_version_carrier_reports_210() -> None:
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((WEB / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((WEB / "package-lock.json").read_text(encoding="utf-8"))
    assert __version__ == "2.1.0"
    assert pyproject["project"]["version"] == __version__
    assert package["version"] == __version__
    assert lock["version"] == __version__
    assert lock["packages"][""]["version"] == __version__


def test_web_brand_subtitle_uses_the_build_version() -> None:
    match = re.search(r'"brand\.sub"\s*:\s*\{\s*zh:\s*"([^"]+)",\s*en:\s*"([^"]+)"', I18N)
    assert match is not None
    zh, en = match.groups()
    assert "{version}" in zh and "{version}" in en
    assert "2.0" not in zh and "2.0" not in en
    header = (WEB / "src" / "components" / "Header.tsx").read_text(encoding="utf-8")
    assert "state?.version ?? pkg.version" in header
    assert 't("brand.sub", { version })' in header


def test_built_dist_matches_the_current_web_assets() -> None:
    dist = WEB / "dist"
    index = (dist / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r"assets/([^\"']+)", index)
    assert assets, "dist/index.html does not reference built assets"
    for asset in assets:
        assert (dist / "assets" / asset).is_file(), asset
    css_asset = next(asset for asset in assets if asset.endswith(".css"))
    js_asset = next(asset for asset in assets if asset.endswith(".js"))
    built_css = (dist / "assets" / css_asset).read_text(encoding="utf-8")
    built_js = (dist / "assets" / js_asset).read_text(encoding="utf-8")
    assert "--dim:#5c6f72" in built_css
    assert "--acc:#0b6f68" in built_css
    assert "Web Workbench · 2.0" not in built_js
    assert "WEB WORKBENCH · 2.0" not in built_js


def test_web_light_tokens_meet_wcag_aa() -> None:
    light = _light_block()
    assert _css_var(light, "dim") == "#5c6f72"
    assert _css_var(light, "acc") == "#0b6f68"
    assert _css_var(light, "acc2") == "#0f766e"
    assert _css_var(light, "blue") == "#1d4ed8"
    gradient = _css_var(light, "grad")
    stops = re.findall(r"#[0-9a-fA-F]{6}", gradient)
    assert stops == ["#0b6f68", "#0f766e", "#1d4ed8"]
    assert contrast("#0f1c1e", "#ffffff") >= 4.5
    assert contrast("#0f1c1e", "#f6f9f9") >= 4.5
    assert contrast(_css_var(light, "dim"), "#ffffff") >= 4.5
    assert contrast(_css_var(light, "dim"), "#f6f9f9") >= 4.5
    assert contrast(_css_var(light, "muted"), "#ffffff") >= 4.5
    for stop in stops:
        assert contrast("#ffffff", stop) >= 4.5, stop
    assert contrast(_css_var(light, "acc"), "#ffffff") >= 4.5
    assert contrast(_css_var(light, "bad"), "#ffffff") >= 4.5


def test_web_dark_tokens_and_chart_labels_meet_wcag_aa() -> None:
    dark = _dark_block()
    assert _css_var(dark, "dim") == "#7f9698"
    assert _css_var(dark, "muted") == "#a9bdbd"
    assert _css_var(dark, "acc") == "#2dd4bf"
    gradient = _css_var(dark, "grad")
    stops = re.findall(r"#[0-9a-fA-F]{6}", gradient)
    assert stops == ["#2dd4bf", "#5eead4", "#60a5fa"]
    for stop in stops:
        assert contrast("#04120f", stop) >= 4.5, stop
    assert contrast(_css_var(dark, "dim"), "#122023") >= 4.5
    assert contrast(_css_var(dark, "muted"), "#0d1719") >= 4.5
    chart = re.search(r"--chart-axis:([^;}\s]+)", dark)
    assert chart is not None
    assert chart.group(1) == "#a3b9bb"
    assert contrast(chart.group(1), "#122023") >= 4.5
    chart_component = (WEB / "src" / "components" / "MemoryChart.tsx").read_text(encoding="utf-8")
    assert 'fontSize="11"' in chart_component
    assert 'fontSize="9"' not in chart_component


def test_web_css_keeps_the_v16_accessibility_rules() -> None:
    for snippet in (
        ".btn:disabled,.btn.primary:disabled{opacity:.48; filter:saturate(.35); cursor:not-allowed",
        ".inp.error,textarea.inp.error,select.inp.error{border-color:var(--bad)",
        ".field-error{",
        ".frow-group .frow.invalid,.ns-row.invalid{",
        ".path-edit{",
        ".fmt{display:flex; flex-direction:column; justify-content:flex-start; height:100%;",
        ".run-actions .toolbar{flex-wrap:wrap; justify-content:flex-end; margin-left:auto}",
        ".empty .s{text-wrap:balance; max-width:360px;",
        ".toast{right:22px; top:22px; bottom:auto;",
        ".toast-close{",
        ".history-table .run-row> :last-child{position:sticky;",
        ".report-summary{",
    ):
        assert snippet in CSS, snippet
    app = (WEB / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "onMouseEnter={() => setPaused(true)}" in app
    assert 'className="toast-close"' in app
    assert 'role={item.kind === "bad" ? "alert" : "status"}' in app
    history = (WEB / "src" / "pages" / "HistoryPage.tsx").read_text(encoding="utf-8")
    assert 'event.key === "Escape"' in history
    assert "previous?.focus?.()" in history
    assert "navigator.clipboard.writeText" in history
    assert "run-report.json" in history


def test_desktop_palette_contrast_and_danger_treatment() -> None:
    assert set(DARK) == set(LIGHT)
    assert LIGHT["acc"] == "#0f766e"
    assert LIGHT["acc2"] == "#0b6f68"
    assert LIGHT["dim"] == "#5c6f72"
    assert LIGHT["muted"] == "#46595c"
    assert LIGHT["danger"] == "#b42318"
    assert DARK["dim"] == "#7f9698"
    assert DARK["muted"] == "#a9bdbd"
    assert DARK["danger"] == "#dc2626"
    for palette in (LIGHT, DARK):
        assert contrast(palette["ink"], palette["card"]) >= 4.5
        assert contrast(palette["muted"], palette["card"]) >= 4.5
        assert contrast(palette["dim"], palette["card"]) >= 4.5
        assert contrast(palette["acc"], palette["on_acc"]) >= 4.5
        assert contrast(palette["danger_text"], palette["card"]) >= 4.5
        assert contrast(palette["on_danger"], palette["danger"]) >= 4.5
        assert contrast(palette["bad"], palette["card"]) >= 4.5
    assert round(contrast("#ffffff", LIGHT["acc"]), 2) == 5.47
    assert round(contrast("#ffffff", DARK["danger"]), 2) == 4.83
    for dark in (False, True):
        qss = stylesheet(dark)
        palette = DARK if dark else LIGHT
        assert f"color: {palette['danger_text']};" in qss
        assert f"background: {palette['danger']};" in qss
        assert "QPushButton:focus { border: 2px solid" in qss
        assert "QMessageBox QPushButton:focus { border: 2px solid" in qss
        assert "min-width: 0" not in qss[qss.index("QMessageBox QLabel") :]
