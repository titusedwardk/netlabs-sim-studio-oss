"""Packaging checks always isolate application storage."""
import pytest


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("NETLABS_SIM_STUDIO_HOME", str(tmp_path))
