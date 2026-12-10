"""Frozen command options run before the desktop entry point is imported."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

from netlabs_sim_studio import __version__, selftest

LAUNCHER = Path(__file__).resolve().parents[2] / "packaging/launcher.py"


def test_version_never_imports_qt_or_the_gui():
    script = """
import builtins, runpy, sys
original_import = builtins.__import__
def guarded(name, *args, **kwargs):
    if name.startswith(('PySide6', 'netlabs_sim_studio.gui')):
        raise AssertionError('version command imported the GUI')
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded
sys.argv = [sys.argv[1], '--version']
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    env = dict(os.environ, PYTHONPATH=str(LAUNCHER.parents[1] / "src"))
    result = subprocess.run([sys.executable, "-c", script, str(LAUNCHER)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"netLabs!UG SIM Studio {__version__}"


@pytest.mark.parametrize("status", [0, 1])
def test_selftest_exit_status_is_preserved(monkeypatch, status):
    monkeypatch.setattr(selftest, "run", lambda: status)
    assert runpy.run_path(str(LAUNCHER))["main"](["--self-test"]) == status


def test_gui_arguments_are_forwarded(monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, "netlabs_sim_studio.gui.app", SimpleNamespace(main=lambda args: calls.append(args) or 7))
    assert runpy.run_path(str(LAUNCHER))["main"](["--fake=sysmo-sja5"]) == 7
    assert calls == [["--fake=sysmo-sja5"]]


@pytest.mark.parametrize("args", [["--version", "--self-test"], ["--self-test", "--fake"], ["--version", "extra"]])
def test_diagnostic_modes_reject_conflicting_arguments(args):
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(LAUNCHER))["main"](args)
    assert exc.value.code == 2
