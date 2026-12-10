from dataclasses import replace
import importlib
import pytest
from netlabs_sim_studio.api import CardRemoved, ReaderInfo
from netlabs_sim_studio.engine import create_service
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.engine.transport import PcscCardService


class Backend:
    def __init__(self):
        self.inventory = [ReaderInfo(0, 'Scripted reader', True)]
        self.callback = None
        self.stops = 0
        self.connects = []

    def list_readers(self):
        return list(self.inventory)

    def connect(self, reader, override):
        self.connects.append((reader, override))
        return FakeCardService({0: 'generic'}).connect(0, override)

    def watch(self, callback):
        self.callback = callback
        def stop():
            self.stops += 1
        return stop


def test_creation_and_imports_never_touch_pcsc(monkeypatch):
    import smartcard.System
    monkeypatch.setattr(smartcard.System, 'readers', lambda: pytest.fail('No hardware access is permitted.'))
    import netlabs_sim_studio.engine.pcsc_io as module
    importlib.reload(module)
    assert create_service().available_profiles()


def test_inventory_and_connect():
    backend = Backend()
    service = PcscCardService(backend)
    assert service.list_readers() == backend.inventory
    assert service.connect(0, 'generic').info.profile_overridden
    assert len(backend.connects) == 1
    with pytest.raises(ValueError):
        service.connect(0, 'unknown')
    with pytest.raises(CardRemoved):
        service.connect(99)
    backend.inventory = [replace(backend.inventory[0], card_present=False)]
    with pytest.raises(CardRemoved):
        service.connect(0)
    assert len(backend.connects) == 1


def test_watch_changes_and_cleanup():
    backend = Backend()
    service = PcscCardService(backend)
    seen = []
    stop = service.watch(seen.append)
    assert seen == [backend.inventory]
    backend.callback()
    assert len(seen) == 1
    backend.inventory = []
    backend.callback()
    assert seen[-1] == [] and len(seen) == 2
    stop()
    stop()
    assert backend.stops == 1
    backend.inventory = [ReaderInfo(1, 'New reader', True)]
    backend.callback()
    assert len(seen) == 2


def test_watch_initial_callback_error_releases_backend():
    backend = Backend()
    service = PcscCardService(backend)
    with pytest.raises(ValueError):
        service.watch(lambda _: (_ for _ in ()).throw(ValueError('UI closed')))
    assert backend.stops == 1


def test_fake_watch():
    service = FakeCardService({0: 'generic'})
    seen = []
    stop = service.watch(seen.append)
    assert seen == [service.list_readers()]
    stop()
    stop()
    with pytest.raises(CardRemoved):
        service.connect(3)
