"""Keep every ops test isolated from the user's application data."""
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def isolated_data_home(monkeypatch, tmp_path):
    monkeypatch.setenv("NETLABS_SIM_STUDIO_HOME", str(tmp_path / "studio"))


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])
