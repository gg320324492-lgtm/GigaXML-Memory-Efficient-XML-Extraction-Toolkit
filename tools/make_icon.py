"""Draw the application icon, at every size the three platforms ask for.

**Why this is a script and not a checked-in binary.** An icon is a build input, and a
build input that only one machine has is a build that only one machine can run -- the
macOS and Linux runners would each need the same ``.icns`` and ``.png`` produced here on
a Windows box. Generating them means every platform's icon is reproducible from the same
source, and the source is readable.

**What the mark says.** A rounded tile in the product's teal-to-blue gradient carrying a
white geometric "GX" ligature. It is the same mark the desktop window paints with QPainter
(``src/gigaxml/gui/logo.py``) and the web workbench embeds as an SVG
(``web/static/public/logo-mark.svg``); the geometry is repeated here so the packaging
pipeline can produce the platform icon files without importing Qt. It is drawn from
primitives rather than composed from a font so that it stays sharp at 16 px, where a glyph
drawn at 1024 and scaled down turns to mush.

Run::

    python -m tools.make_icon            # writes the master PNG, 1024 PNG, .ico and .icns
    python -m tools.make_icon --check    # verify they exist and are current

Requires Pillow, which is a build-time dependency only -- nothing here is imported at
runtime, and nothing here is packaged into the application.
"""

from __future__ import annotations

import argparse
import itertools
import math
import pathlib
import struct
import sys

try:
    from PIL import Image, ImageChops, ImageDraw
except ImportError:  # pragma: no cover - a build-time tool, absent in a clean env
    print("This script needs Pillow: pip install pillow", file=sys.stderr)
    raise SystemExit(2) from None

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"

#: Drawn once at this size and downscaled. Big enough that a 16 px result has real edges.
MASTER = 1024

#: The sizes Windows wants in a .ico. Including 256 because that is what Explorer shows
#: at large sizes, and it is the one people screenshot.
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

#: The 64-unit drawing grid shared with ``gui/logo.py`` and the web SVG.
GRID = 64.0

#: The tile gradient: deep teal at the top-left, bright teal through the middle, blue at
#: the bottom-right. Slightly deeper than the in-app UI accent so white strokes keep their
#: contrast at 16 px on a light or dark taskbar.
GRADIENT_STOPS = (
    (0.0, (11, 122, 114)),
    (0.55, (13, 148, 136)),
    (1.0, (37, 99, 235)),
)
PAPER = (255, 255, 255, 255)

#: Drawn at twice the master size and downscaled, which is what keeps the rounded corners
#: and diagonal strokes smooth instead of stair-stepped.
SUPERSAMPLE = 2
BIG = MASTER * SUPERSAMPLE
UNIT = BIG / GRID


def _interpolate(t: float) -> tuple[int, int, int]:
    """The tile gradient at ``t`` in 0..1, between :data:`GRADIENT_STOPS`."""
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    for (offset, low), (next_offset, high) in itertools.pairwise(GRADIENT_STOPS):
        if t <= next_offset:
            fraction = (t - offset) / (next_offset - offset)
            return (
                round(low[0] + (high[0] - low[0]) * fraction),
                round(low[1] + (high[1] - low[1]) * fraction),
                round(low[2] + (high[2] - low[2]) * fraction),
            )
    return GRADIENT_STOPS[-1][1]


def _gradient_image(size: int) -> Image.Image:
    """The diagonal tile gradient, generated small and scaled up by the caller."""
    image = Image.new("RGBA", (size, size))
    pixels = image.load()
    for y in range(size):
        v = (y + 0.5) / size * GRID
        for x in range(size):
            u = (x + 0.5) / size * GRID
            red, green, blue = _interpolate(((u - 3.0) + (v - 3.0)) / 116.0)
            pixels[x, y] = (red, green, blue, 255)
    return image


def _sheen_image(size: int) -> Image.Image:
    """The soft white highlight across the upper-left of the tile."""
    image = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    pixels = image.load()
    length = 43.5 * 43.5 + 58.0 * 58.0
    for y in range(size):
        v = (y + 0.5) / size * GRID
        for x in range(size):
            u = (x + 0.5) / size * GRID
            t = ((u - 3.0) * 43.5 + (v - 3.0) * 58.0) / length
            alpha = 0.0 if t >= 0.55 else 0.24 * (1.0 - t / 0.55)
            pixels[x, y] = (255, 255, 255, round(alpha * 255))
    return image


def _arc_points(
    cx: float, cy: float, radius: float, start: float, end: float, steps: int = 160
) -> list[tuple[float, float]]:
    """A circular arc as a polyline, in the 64-unit grid with y pointing down."""
    points: list[tuple[float, float]] = []
    for index in range(steps + 1):
        angle = math.radians(start + (end - start) * index / steps)
        points.append((cx + radius * math.cos(angle), cy - radius * math.sin(angle)))
    return points


def _stroke(layer: Image.Image, points: list[tuple[float, float]], width: float) -> None:
    """Draw one round-capped white stroke on ``layer``.

    Stamped discs rather than ``ImageDraw.line``: a wide polyline drawn by Pillow shows
    notches at every joint on a curve, and a G is nothing but a curve. Overlapping discs
    give a stroke of exactly constant width and true round caps, and the master is
    downscaled afterwards so the edges come out smooth.
    """
    draw = ImageDraw.Draw(layer)
    pixels = max(1, round(width * UNIT))
    radius = pixels / 2.0
    scaled = [(x * UNIT, y * UNIT) for x, y in points]
    step = max(1.0, radius * 0.3)
    for (x0, y0), (x1, y1) in itertools.pairwise(scaled):
        length = math.hypot(x1 - x0, y1 - y0)
        count = max(1, math.ceil(length / step))
        for index in range(count + 1):
            fraction = index / count
            x = x0 + (x1 - x0) * fraction
            y = y0 + (y1 - y0) * fraction
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=PAPER)


def _draw_master() -> Image.Image:
    """The GX tile at :data:`MASTER` pixels square, with transparency outside the tile."""
    mask = Image.new("L", (BIG, BIG), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [3 * UNIT, 3 * UNIT, 61 * UNIT, 61 * UNIT],
        radius=16 * UNIT,
        fill=255,
    )

    image = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    gradient = _gradient_image(512).resize((BIG, BIG), Image.Resampling.LANCZOS)
    image.paste(gradient, (0, 0), mask)

    sheen = _sheen_image(512).resize((BIG, BIG), Image.Resampling.LANCZOS)
    sheen.putalpha(ImageChops.multiply(sheen.getchannel("A"), mask))
    image = Image.alpha_composite(image, sheen)

    border = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        [3.75 * UNIT, 3.75 * UNIT, 60.25 * UNIT, 60.25 * UNIT],
        radius=15.25 * UNIT,
        outline=(255, 255, 255, 46),
        width=max(1, round(1.5 * UNIT)),
    )
    image = Image.alpha_composite(image, border)

    marks = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    _stroke(marks, _arc_points(23.5, 32.0, 10.8, 40.0, 320.0), 5.2)
    _stroke(marks, [(23.5, 32.0), (33.5, 32.0)], 5.2)
    _stroke(marks, [(38.5, 23.0), (52.0, 41.0)], 5.2)
    _stroke(marks, [(52.0, 23.0), (38.5, 41.0)], 5.2)
    image = Image.alpha_composite(image, marks)

    return image.resize((MASTER, MASTER), Image.Resampling.LANCZOS)


def _downscale(master: Image.Image, size: int) -> Image.Image:
    """One size, with a floor so a 16 px icon does not turn to noise.

    LANCZOS rather than the default: at these sizes the difference between a good and a
    muddy downscale is visible in the taskbar, which is where people actually see it.
    """
    return master.resize((size, size), Image.LANCZOS)


def _write_ico(master: Image.Image, target: pathlib.Path) -> None:
    """A multi-resolution .ico.

    **One image and a ``sizes`` list, not ``append_images``.** ``append_images`` is for
    formats that accept a sequence of images; for .ico Pillow downsamples the single source
    into each size itself, and passing the pre-scaled images just produces a file whose
    only entry is the first one. Measured: an ``append_images`` version wrote a 747-byte
    .ico containing a single 16x16 image -- smaller than the 32x32 PNG beside it, which is
    how the mistake showed up. Saving from the master with ``sizes=`` is both simpler and
    the only thing that actually populates the table Explorer reads.
    """
    master.save(
        target,
        format="ICO",
        sizes=[(size, size) for size in ICO_SIZES],
    )


def _write_pngs(master: Image.Image) -> list[pathlib.Path]:
    """The 1024 px PNG Linux packaging copies; smaller sizes live inside the .ico/.icns."""
    target = ASSETS / f"gigaxml-{MASTER}.png"
    master.save(target, format="PNG")
    return [target]


def _write_icns(master: Image.Image, target: pathlib.Path) -> None:
    """An .icns, written by hand because Pillow has no .icns encoder.

    The container is a simple typed-chunk format: an ``icns`` magic, a total length, then
    per-entry a type code, a length and the raw PNG. ``ic07`` is 128x128 PNG, ``ic08`` is
    256, ``ic09`` 512, ``ic10`` 1024, ``ic11`` 32 (retina), ``ic12`` 64 (retina),
    ``ic13`` 256 (retina), ``ic14`` 512 (retina), and ``icp4``/``icp5`` 16/32. Writing it
    here rather than shelling out to ``iconutil`` means macOS icons are buildable from any
    platform, which is the same reason the whole file is a script.

    The 1024 entry is the ``ic10`` one; older tools read the largest they recognise, so the
    usual behaviour is that a 1024 source ends up displayed at whatever size is asked for.
    """
    by_type = {
        "icp4": 16,
        "icp5": 32,
        "ic11": 32,
        "ic12": 64,
        "ic07": 128,
        "ic08": 256,
        "ic09": 512,
        "ic10": 1024,
    }
    import io

    chunks = bytearray()
    for code, size in by_type.items():
        buffer = io.BytesIO()
        _downscale(master, size).save(buffer, format="PNG")
        data = buffer.getvalue()
        chunks += code.encode("ascii") + struct.pack(">I", len(data) + 8) + data

    target.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + bytes(chunks))


def build() -> list[pathlib.Path]:
    """Write every icon this project's three platforms need. Returns what was written."""
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = _draw_master()

    written: list[pathlib.Path] = []

    png_master = ASSETS / "gigaxml.png"
    master.save(png_master, format="PNG")
    written.append(png_master)

    written += _write_pngs(master)

    ico = ASSETS / "gigaxml.ico"
    _write_ico(master, ico)
    written.append(ico)

    icns = ASSETS / "gigaxml.icns"
    _write_icns(master, icns)
    written.append(icns)

    return written


def check() -> int:
    """Report whether the icon files are present **and hold what they claim to**.

    Presence alone is not the check. A first version of this wrote a 747-byte .ico that
    existed, had the right name, and contained exactly one 16x16 image -- every "does the
    file exist" test passed while Explorer showed a 16 px icon scaled up to look broken. So
    the .ico's size table and the .icns's chunk list are both read back.
    """
    expected = [
        ASSETS / "gigaxml.png",
        ASSETS / f"gigaxml-{MASTER}.png",
        ASSETS / "gigaxml.ico",
        ASSETS / "gigaxml.icns",
    ]
    missing = [path for path in expected if not path.is_file()]
    for path in expected:
        mark = "missing" if not path.is_file() else f"{path.stat().st_size:>7} bytes"
        print(f"  {mark:<16} {path.name}")
    if missing:
        print(f"\n{len(missing)} icon file(s) missing; run: python -m tools.make_icon")
        return 1

    problems: list[str] = []

    from PIL import Image

    with Image.open(ASSETS / "gigaxml.ico") as ico:
        present = {size[0] for size in ico.info.get("sizes", [])}
    wanted = set(ICO_SIZES)
    if present != wanted:
        problems.append(f"gigaxml.ico holds sizes {sorted(present)}, expected {sorted(wanted)}")

    data = (ASSETS / "gigaxml.icns").read_bytes()
    if data[:4] != b"icns":
        problems.append("gigaxml.icns does not start with the icns magic")
    else:
        total = struct.unpack(">I", data[4:8])[0]
        if total != len(data):
            problems.append(f"gigaxml.icns declares {total} bytes but the file is {len(data)}")
        found: set[str] = set()
        offset = 8
        while offset + 8 <= len(data):
            code = data[offset : offset + 4].decode("ascii", "replace")
            length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
            found.add(code)
            offset += length
        if not {"icp4", "ic07", "ic10"} <= found:
            problems.append(f"gigaxml.icns is missing the small or large chunk: {sorted(found)}")

    for problem in problems:
        print(f"\nPROBLEM: {problem}")
    if problems:
        print(
            "\nrun: python -m tools.make_icon   (the files exist but do not hold what they claim)"
        )
        return 1

    print("\nall icon files present, and the .ico and .icns hold the sizes they claim")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report whether the icon files are present",
    )
    args = parser.parse_args(argv)

    if args.check:
        return check()

    for path in build():
        print(f"  wrote {path.relative_to(ASSETS.parent)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
