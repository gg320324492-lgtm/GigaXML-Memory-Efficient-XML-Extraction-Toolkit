"""``python -m gigaxml.web`` -- the same entry point as ``python -m gigaxml.web.server``."""

from __future__ import annotations

from gigaxml.web.server import main

if __name__ == "__main__":
    raise SystemExit(main())
