"""Exercise the spec with hooks that cannot discover installed project data."""
from pathlib import Path
import runpy
import sys
from types import ModuleType, SimpleNamespace


def test_source_assets_and_only_required_qt_modules_are_collected(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    hooks = ModuleType("PyInstaller.utils.hooks")
    hooks.collect_all = lambda package: ([], [], [])
    hooks.collect_dynamic_libs = lambda package: []
    hooks.collect_submodules = lambda package: []
    hooks.copy_metadata = lambda package: [(f"{package}.dist-info", f"{package}.dist-info")]
    for name in ("PyInstaller", "PyInstaller.utils"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)
    qt_hooks = ModuleType("PyInstaller.utils.hooks.qt")
    plugin_files = [f"lib{name}.so" for name in ("qoffscreen", "qxcb", "qsvg", "qtvirtualkeyboardplugin", "qpdf", "qgtk3")]
    qt_hooks.pyside6_library_info = SimpleNamespace(collect_plugins=lambda category: [(name, category) for name in plugin_files])
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks.qt", qt_hooks)
    analyses = []

    def analysis(scripts, **kwargs):
        analyses.append(kwargs)
        plugins = qt_hooks.pyside6_library_info.collect_plugins("platforms")
        assert [name for name, target in plugins] == ["libqoffscreen.so", "libqxcb.so", "libqsvg.so"]
        return SimpleNamespace(pure=[], scripts=scripts, binaries=[], datas=kwargs["datas"])

    runpy.run_path(str(root / "packaging/netlabs-sim-studio.spec"), init_globals={
        "SPECPATH": str(root / "packaging"), "Analysis": analysis,
        "PYZ": lambda *args, **kwargs: None, "EXE": lambda *args, **kwargs: None,
        "COLLECT": lambda *args, **kwargs: None, "BUNDLE": lambda *args, **kwargs: None,
    })
    options = analyses[0]
    assets = [(Path(source), target) for source, target in options["datas"] if target.endswith("gui/assets")]
    assert assets == [(root / "src/netlabs_sim_studio/gui/assets", "netlabs_sim_studio/gui/assets")]
    assert (assets[0][0] / "fonts/instrument-sans-latin-400.ttf").is_file()
    assert "smartcard.pcsc.PCSCContext" not in options["hiddenimports"]
    assert ("cmd2.dist-info", "cmd2.dist-info") in options["datas"]
    assert {"PySide6.QtWebEngineCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia",
            "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.Qt3DCore", "PySide6.QtDesigner",
            "PySide6.QtDataVisualization"} <= set(options["excludes"])
    assert not {"PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg"} & set(options["excludes"])
