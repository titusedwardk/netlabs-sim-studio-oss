# -*- mode: python ; coding: utf-8 -*-
"""Onedir desktop bundle. Build from the repository root with PyInstaller."""
import sys
from pathlib import Path

import PySide6
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules, copy_metadata
from PyInstaller.utils.hooks.qt import pyside6_library_info

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
datas = [(str(ROOT / "packaging/linux/netlabs-sim-studio.svg"), "icons"),
         (str(ROOT / "src/netlabs_sim_studio/corenet/_pyhss_remote.py"), "netlabs_sim_studio/corenet"),
         # Source checkout builds must include assets/fonts/*.ttf and the whole
         # assets tree even when the application package is not installed.
         (str(ROOT / "src/netlabs_sim_studio/gui/assets"), "netlabs_sim_studio/gui/assets")]
binaries = []
hiddenimports = collect_submodules("netlabs_sim_studio")
# pySim's card-library imports are followed by Analysis. Collecting *all* of
# pySim also bundles unrelated eSIM servers, trace sniffers and Twisted.
for package in ("osmocom", "smartcard"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden
# pySim.log selects its styling API using cmd2.__version__, which cmd2 reads
# from distribution metadata rather than a version constant in its module.
datas += copy_metadata("cmd2")
# Qt hooks collect the platform (including offscreen), image and SVG plugins
# required by these four modules. Collecting all plugins pulls in QML, PDF,
# Multimedia and other large, unused Qt libraries through native dependencies.
qt_modules = {"QtCore", "QtGui", "QtWidgets", "QtSvg"}
# Pygments' optional bitmap formatter otherwise brings in all of Pillow.
excludes = ["tkinter", "pytest", "pygments.formatters.img", "PIL",
            "cffi.verifier", "cffi.recompiler", "setuptools", "_distutils_hack"] + [
    f"PySide6.{name}" for name in PySide6.__all__ if name not in qt_modules
]
binaries += collect_dynamic_libs("smartcard")
hiddenimports += ["smartcard.scard", "cryptography.hazmat.primitives.kdf.scrypt"]

# Excluding Python Qt modules alone does not exclude native plugins: the
# virtual keyboard pulls in Quick/QML and the PDF image reader pulls in QtPdf.
# The GTK theme plugin also bundles a second UI toolkit. Filter these optional
# plugins before Analysis follows their native library dependencies.
collect_plugins = pyside6_library_info.collect_plugins


def studio_plugins(plugin_type):
    return [(source, target) for source, target in collect_plugins(plugin_type)
            if not any(name in Path(source).name.lower()
                       for name in ("qtvirtualkeyboard", "qpdf", "qgtk3"))]


pyside6_library_info.collect_plugins = studio_plugins
try:
    a = Analysis([str(ROOT / "packaging/launcher.py")], pathex=[str(ROOT / "src")],
                 binaries=binaries, datas=datas, hiddenimports=hiddenimports,
                 hookspath=[str(ROOT / "packaging/linux/hooks")], runtime_hooks=[], excludes=excludes, noarchive=False)
finally:
    pyside6_library_info.collect_plugins = collect_plugins

# No QTranslator is installed by this English-language application. Qt's
# unrelated framework translations otherwise occupy another 7 MB.
a.datas = [entry for entry in a.datas if not entry[0].replace("\\", "/").startswith("PySide6/Qt/translations/")]

strip_binaries = sys.platform.startswith("linux")
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="netlabs-sim-studio",
          debug=False, bootloader_ignore_signals=False, strip=strip_binaries, upx=False, console=False,
          target_arch=None, codesign_identity=None, entitlements_file=None)
collection = COLLECT(exe, a.binaries, a.datas, strip=strip_binaries, upx=False, name="netlabs-sim-studio")
if sys.platform == "darwin":
    app = BUNDLE(collection, name="netLabs!UG SIM Studio.app", bundle_identifier="ug.netlabs.sim-studio",
                 info_plist={"CFBundleShortVersionString": "0.1.0", "NSHighResolutionCapable": True,
                             "NSHumanReadableCopyright": "netLabs!UG"})
