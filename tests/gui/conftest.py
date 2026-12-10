"""GUI tests never write to the user's home or create PC/SC contexts."""
import pytest


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME', str(tmp_path))
