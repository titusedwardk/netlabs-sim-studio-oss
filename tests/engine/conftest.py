"""All persistence is isolated; tests never open PC/SC."""
import pytest


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME', str(tmp_path))
