"""Keep synthetic persistence isolated and repeated cryptographic workflows affordable."""
import gc

import pytest


@pytest.fixture(scope='session', autouse=True)
def managed_cyclic_gc():
    """Keep automatic cyclic collection out of the serial card worker."""
    enabled = gc.isenabled()
    gc.disable()
    yield
    if enabled:
        gc.enable()


@pytest.fixture(scope='module', autouse=True)
def collect_qt_cycles_on_main_thread(managed_cyclic_gc):
    """Destroy unreachable Qt wrappers on the test/GUI thread after worker shutdown.

    Automatic cyclic GC can run during allocations on a card worker. With
    PySide6/Python 3.14 that can destroy old GUI objects on that thread and hang
    or segfault in Shiboken. Collect at module boundaries, after per-test widgets
    and serial workers have been closed. Scanning pySim's large static object
    graph after every individual test otherwise adds around 25 seconds.
    """
    try:
        yield
    finally:
        gc.collect()


@pytest.fixture(autouse=True)
def vault_kdf_cost(request, monkeypatch, tmp_path):
    """Use real scrypt with a small cost for synthetic workflow tests.

    The production-cost regression opts out with indirect parameter ``None``.
    AES-GCM, salts, authentication failures and every vault operation still run;
    no production setting or environment switch reduces password security.
    """
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME', str(tmp_path))
    from netlabs_sim_studio import vault
    cost = getattr(request, 'param', 2**10)
    if cost is not None:
        monkeypatch.setattr(vault, '_N', cost)
    return vault._N
