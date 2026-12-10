"""Offline frozen-build checks. No PC/SC context or user data is opened."""
from __future__ import annotations

import importlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import traceback

from . import __version__

ASSETS = Path(__file__).with_name("gui") / "assets"
FONT_FILES = tuple(f"fonts/instrument-sans-latin-{weight}.ttf" for weight in (400, 500, 600, 700)) + (
    "fonts/instrument-sans-latin-variable.woff2",
    "fonts/ibm-plex-mono-latin-400.woff2",
    "fonts/ibm-plex-mono-latin-500.woff2",
)
IMAGE_FILES = tuple(f"brand/icon-{size}.png" for size in (16, 32, 48, 64, 128, 256, 512, 1024)) + (
    "brand/netlabs-logo@2x.png", "brand/netlabs-logo-dark@2x.png",
)
SVG_FILES = tuple(f"{name}-{mode}.svg" for name in ("check", "chevron", "chevron-up")
                  for mode in ("dark", "light")) + ("brand/netlabs-sim-studio.svg",)


class _CheckFailed(Exception):
    """A failure message containing only build metadata, never user data."""


def _check_assets() -> int:
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QFontDatabase, QIcon, QImage
    from PySide6.QtSvg import QSvgRenderer

    required = set(FONT_FILES + IMAGE_FILES + SVG_FILES)
    required.update({"fonts/Instrument-Sans-OFL.txt", "fonts/IBM-Plex-Mono-OFL.txt"})
    for name in sorted(required):
        if not (ASSETS / name).is_file():
            raise _CheckFailed(f"missing asset: {name}")
    # Also validate future assets, while the manifest catches missing trees.
    assets = sorted(path for path in ASSETS.rglob("*") if path.suffix.lower() in
                    {".ttf", ".woff2", ".png", ".svg"})
    for path in assets:
        name = path.relative_to(ASSETS).as_posix()
        if path.suffix.lower() in {".ttf", ".woff2"}:
            font_id = QFontDatabase.addApplicationFont(str(path))
            try:
                if font_id < 0 or not QFontDatabase.applicationFontFamilies(font_id):
                    raise _CheckFailed(f"font cannot load: {name}")
            finally:
                if font_id >= 0:
                    QFontDatabase.removeApplicationFont(font_id)
        elif path.suffix.lower() == ".svg":
            if not QSvgRenderer(str(path)).isValid() or QIcon(str(path)).pixmap(QSize(32, 32)).isNull():
                raise _CheckFailed(f"SVG cannot load: {name}")
        elif QImage(str(path)).isNull() or QIcon(str(path)).pixmap(QSize(32, 32)).isNull():
            raise _CheckFailed(f"image cannot load: {name}")
    return len(assets)


def _check_window(app) -> None:
    from .engine.fake import FakeCardService
    from .gui.app import MainWindow
    from .gui.context import Context
    from .gui.tabs import MODULE_NAMES

    ctx = Context(FakeCardService({0: "sysmo-sja5"}))
    window = None
    try:
        window = MainWindow(ctx)
        if len(window.modules) != len(MODULE_NAMES):
            raise _CheckFailed("one or more GUI tabs are missing")
        window.show()
        ctx.start()
        ctx.connect_card(0)
        deadline = time.monotonic() + 10
        while ctx.snapshot() is None or ctx._jobs:
            app.processEvents()
            if time.monotonic() >= deadline:
                raise _CheckFailed("fake-card read timed out")
            time.sleep(0.01)
        if window.grab().isNull():
            raise _CheckFailed("main window cannot render")
    finally:
        if window is not None:
            window.close()
            window.deleteLater()
        ctx.shutdown()
        app.processEvents()


def run() -> int:
    """Check assets, dependencies and the offscreen fake-card GUI; print one line."""
    keys = ("NETLABS_SIM_STUDIO_HOME", "QT_QPA_PLATFORM")
    previous = {key: os.environ.get(key) for key in keys}
    stage = "startup"
    try:
        with TemporaryDirectory(prefix="netlabs-selftest-") as home:
            os.environ["NETLABS_SIM_STUDIO_HOME"] = home
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            for name in ("pySim", "smartcard", "cryptography", "Cryptodome"):
                stage = f"import {name}"
                importlib.import_module(name)
            stage = "Qt startup"
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance() or QApplication(["netlabs-sim-studio-selftest"])
            if app.platformName() != "offscreen":
                raise _CheckFailed("self-test requires the offscreen Qt platform")
            stage = "assets"
            count = _check_assets()
            stage = "fake-card GUI"
            _check_window(app)
        print(f"netLabs!UG SIM Studio {__version__} self-test: PASS ({count} assets, 4 dependencies, fake-card GUI)")
        return 0
    except Exception as exc:
        detail = str(exc) if isinstance(exc, _CheckFailed) else type(exc).__name__
        if not isinstance(exc, _CheckFailed):
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            detail += f" at {Path(frame.filename).name}:{frame.lineno}"
        print(f"netLabs!UG SIM Studio {__version__} self-test: FAIL ({stage}: {detail})")
        return 1
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    raise SystemExit(run())
