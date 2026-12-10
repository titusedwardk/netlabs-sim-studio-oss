"""Build diagnostics must fail on incomplete assets and never open hardware."""
import importlib
import os
from pathlib import Path
import shutil

import pytest

from netlabs_sim_studio import selftest


def test_selftest_reads_fake_card_and_restores_environment(qapp, monkeypatch, tmp_path, capsys):
    from netlabs_sim_studio import engine
    from netlabs_sim_studio.gui.context import Context
    import smartcard.scard

    def no_hardware(*args, **kwargs):
        pytest.fail("self-test must never establish a real PC/SC context")

    monkeypatch.setattr(engine, "create_service", no_hardware)
    monkeypatch.setattr(smartcard.scard, "SCardEstablishContext", no_hardware)
    homes = []
    original_init = Context.__init__

    def isolated_init(ctx, *args, **kwargs):
        homes.append(Path(os.environ["NETLABS_SIM_STUDIO_HOME"]))
        assert homes[-1] != tmp_path
        assert list(homes[-1].iterdir()) == []
        original_init(ctx, *args, **kwargs)

    monkeypatch.setattr(Context, "__init__", isolated_init)
    monkeypatch.setenv("QT_QPA_PLATFORM", "caller-platform")
    assert selftest.run() == 0
    assert os.environ["NETLABS_SIM_STUDIO_HOME"] == str(tmp_path)
    assert os.environ["QT_QPA_PLATFORM"] == "caller-platform"
    assert homes and not homes[0].exists()
    assert list(tmp_path.iterdir()) == []
    output = capsys.readouterr().out.splitlines()
    assert len(output) == 1
    assert "self-test: PASS (24 assets, 4 dependencies, fake-card GUI)" in output[0]


@pytest.mark.parametrize("asset", [
    "fonts/instrument-sans-latin-600.ttf",
    "brand/netlabs-logo@2x.png",
    "brand/icon-512.png",
    "chevron-light.svg",
])
@pytest.mark.parametrize("missing", [True, False])
def test_selftest_rejects_missing_or_corrupt_assets(qapp, monkeypatch, tmp_path, capsys, asset, missing):
    assets = tmp_path / "assets"
    shutil.copytree(selftest.ASSETS, assets)
    path = assets / asset
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"invalid visual asset")
    monkeypatch.setattr(selftest, "ASSETS", assets)
    assert selftest.run() == 1
    output = capsys.readouterr().out.splitlines()
    assert len(output) == 1 and "self-test: FAIL" in output[0]
    assert asset in output[0]


@pytest.mark.parametrize("dependency", ["pySim", "smartcard", "cryptography", "Cryptodome"])
def test_selftest_rejects_missing_dependencies(monkeypatch, dependency, capsys):
    original_import = importlib.import_module

    def missing(name, *args, **kwargs):
        if name == dependency:
            raise ModuleNotFoundError("arbitrary exception data must not be printed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", missing)
    assert selftest.run() == 1
    output = capsys.readouterr().out
    assert f"FAIL (import {dependency}: ModuleNotFoundError at " in output
    assert "arbitrary exception data" not in output


def test_selftest_reports_gui_failure_and_restores_unset_environment(monkeypatch, capsys):
    monkeypatch.delenv("NETLABS_SIM_STUDIO_HOME")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(selftest, "_check_assets", lambda: 24)

    def broken_window(app):
        raise RuntimeError("arbitrary exception data must not be printed")

    monkeypatch.setattr(selftest, "_check_window", broken_window)
    assert selftest.run() == 1
    assert "NETLABS_SIM_STUDIO_HOME" not in os.environ
    assert "QT_QPA_PLATFORM" not in os.environ
    assert "FAIL (fake-card GUI: RuntimeError at " in capsys.readouterr().out
