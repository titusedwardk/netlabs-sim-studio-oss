import threading
from PySide6.QtCore import QThread
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.tabs import load_tabs
from doubles import FakeService


def test_serial_worker_and_callbacks(qtbot):
    ctx = Context(FakeService())
    results = []
    worker_ids = []
    try:
        for n in range(3):
            ctx.run(lambda n=n: (worker_ids.append(threading.get_ident()), n)[1], lambda n: results.append((n, QThread.currentThread())))
        qtbot.waitUntil(lambda: len(results) == 3)
        assert [n for n, _ in results] == [0, 1, 2]
        assert len(set(worker_ids)) == 1
        assert worker_ids[0] != threading.get_ident()
        assert all(thread == ctx.thread() for _, thread in results)
    finally:
        ctx.shutdown()


def test_registry_skips_missing():
    assert load_tabs(('this_module_does_not_exist',)) == []


def test_card_removal_resets_state(qtbot):
    service = FakeService()
    ctx = Context(service)
    try:
        ctx.start()
        qtbot.waitUntil(lambda: service.callback is not None)
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None)
        service.callback([])
        qtbot.waitUntil(lambda: ctx.session() is None)
        assert ctx.snapshot() is None
        assert not ctx.pending
    finally:
        ctx.shutdown()


def test_shutdown_closes_session_even_before_callback(qtbot):
    service = FakeService()
    ctx = Context(service)
    ctx.connect_card(0)
    ctx.shutdown()
    assert service.card.closed
    assert not ctx.worker_thread.isRunning()


def test_old_card_error_does_not_drop_new_generation(qtbot):
    from netlabs_sim_studio.api import CardRemoved
    ctx = Context(FakeService())
    seen = []
    try:
        ctx.run(lambda: (_ for _ in ()).throw(CardRemoved('Removed.')), on_error=lambda exc: seen.append(exc))
        ctx.drop_card()
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None)
        assert len(seen) == 1
        assert ctx.session() is not None
    finally:
        ctx.shutdown()


def test_lazy_vault_only_opens_on_explicit_action(qtbot, monkeypatch):
    import sys
    from types import ModuleType
    from doubles import FakeVault
    fake = ModuleType('netlabs_sim_studio.vault')
    opened = []
    fake.open_vault = lambda: (opened.append(True) or FakeVault())
    monkeypatch.setitem(sys.modules, fake.__name__, fake)
    ctx = Context(FakeService())
    try:
        assert not ctx.vault().enabled
        assert ctx.vault().get('synthetic-iccid') is None
        assert opened == []
        ctx.vault().set_enabled(True, 'synthetic-test-passphrase')
        assert opened == [True]
        assert ctx.settings()['vault_enabled'] is True
        assert ctx.vault().unlocked
        ctx.vault().lock()
        assert not ctx.vault().unlocked
    finally:
        ctx.shutdown()


def test_registry_propagates_internal_missing_dependency(monkeypatch):
    import netlabs_sim_studio.gui.tabs as registry
    import pytest
    def broken(name):
        raise ModuleNotFoundError('Missing inner dependency', name='unavailable_dependency')
    monkeypatch.setattr(registry, 'import_module', broken)
    with pytest.raises(ModuleNotFoundError, match='inner dependency'):
        registry.load_tabs(('a_tab',))


def test_worker_origin_events_are_delivered_on_gui_thread(qtbot):
    ctx = Context(FakeService())
    seen = []
    ctx.subscribe('vault', lambda value: seen.append((value, QThread.currentThread())))
    try:
        ctx.run(lambda: ctx.emit('vault', 'synthetic-event'))
        qtbot.waitUntil(lambda: bool(seen))
        assert seen == [('synthetic-event', ctx.thread())]
    finally:
        ctx.shutdown()
