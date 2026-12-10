"""Real package integration, isolated filesystem and in-memory cards only."""
import pytest
from netlabs_sim_studio.api import AdmFormat
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.app import MainWindow


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME', str(tmp_path))


def worker(ctx, qtbot, fn):
    """Run a card operation on the real serial GUI worker and propagate failures."""
    result, errors = [], []
    ctx.run(fn, result.append, errors.append)
    qtbot.waitUntil(lambda: not ctx._jobs, timeout=5000)
    if errors:
        raise errors[0]
    assert result
    return result[0]


@pytest.fixture
def studio(qtbot):
    windows = []
    def create(profile='sysmo-sja2', theme='dark', adm=True):
        ctx = Context(FakeCardService({0: profile}))
        ctx.settings()['theme'] = theme
        window = MainWindow(ctx)
        windows.append(window)
        qtbot.addWidget(window)
        window.resize(1440, 900)
        window.show()
        ctx.start()
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None and not ctx._jobs, timeout=5000)
        if adm:
            fmt = AdmFormat.ASCII_UPPER if profile == 'eastcompeace' else AdmFormat.ASCII
            value = 'abcd1234' if profile == 'eastcompeace' else '12345678'
            ctx.adm = worker(ctx, qtbot, lambda: ctx.session().verify_adm(value, fmt, confirmed=True))
            ctx.emit('adm', ctx.adm)
            qtbot.waitUntil(lambda: not ctx._jobs)
        return ctx, window
    yield create
    for window in windows:
        window.close()
