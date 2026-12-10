"""Keep every ops test isolated from the user's application data."""
import pytest


@pytest.fixture(autouse=True)
def isolated_data_home(monkeypatch, tmp_path):
    monkeypatch.setenv("NETLABS_SIM_STUDIO_HOME", str(tmp_path / "studio"))
