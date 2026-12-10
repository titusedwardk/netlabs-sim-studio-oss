"""Lazy PC/SC inventory and hot-plug service with an injectable backend."""
from __future__ import annotations

from threading import RLock
from typing import Callable, Protocol
from netlabs_sim_studio.api import CardSession, CardRemoved, ReaderInfo, StudioError
from .profiles import PROFILES


class Backend(Protocol):
    """Inject this boundary to test service behavior without any PC/SC access."""
    def list_readers(self) -> list[ReaderInfo]: ...
    def connect(self, reader: ReaderInfo, profile_override: str | None) -> CardSession: ...
    def watch(self, callback: Callable[[], None]) -> Callable[[], None]: ...


class PyscardBackend:
    """All smartcard imports and context creation occur only when explicitly called."""
    def list_readers(self) -> list[ReaderInfo]:
        """Read reader/card presence without connecting to or resetting a card."""
        from smartcard.System import readers
        from smartcard import scard
        names = [str(reader) for reader in readers()]
        if not names:
            return []
        status, context = scard.SCardEstablishContext(scard.SCARD_SCOPE_USER)
        if status != scard.SCARD_S_SUCCESS:
            raise StudioError('Unable to establish a PC/SC reader inventory context.')
        try:
            status, states = scard.SCardGetStatusChange(context, 0, [(n, scard.SCARD_STATE_UNAWARE) for n in names])
            if status != scard.SCARD_S_SUCCESS:
                raise StudioError('Unable to query current PC/SC card presence.')
            presence = {name: bool(flags & scard.SCARD_STATE_PRESENT) for name, flags, _atr in states}
            return [ReaderInfo(index, name, presence.get(name, False)) for index, name in enumerate(names)]
        finally:
            scard.SCardReleaseContext(context)

    def connect(self, reader: ReaderInfo, profile_override: str | None) -> CardSession:
        """Open the selected real reader only on the caller's explicit connect operation."""
        from .pcsc_io import open_session
        return open_session(reader, profile_override)

    def watch(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Subscribe to both card and reader hot-plug events; unsubscribe releases observers."""
        from smartcard.CardMonitoring import CardMonitor, CardObserver
        from smartcard.ReaderMonitoring import ReaderMonitor, ReaderObserver
        class Cards(CardObserver):
            def update(self, observable, actions):
                try:
                    callback()
                except Exception:
                    # The service performs an explicit initial refresh which can report
                    # errors. Monitor threads must not die or print exception payloads.
                    pass
        class Readers(ReaderObserver):
            def update(self, observable, actions):
                try:
                    callback()
                except Exception:
                    # The service performs an explicit initial refresh which can report
                    # errors. Monitor threads must not die or print exception payloads.
                    pass
        card_monitor, reader_monitor = CardMonitor(), ReaderMonitor()
        cards, reader_observer = Cards(), Readers()
        card_monitor.addObserver(cards)
        try:
            reader_monitor.addObserver(reader_observer)
        except Exception:
            card_monitor.deleteObserver(cards)
            raise
        stopped = False
        def unsubscribe():
            nonlocal stopped
            if not stopped:
                stopped = True
                card_monitor.deleteObserver(cards)
                reader_monitor.deleteObserver(reader_observer)
        return unsubscribe


class PcscCardService:
    """CardService implemented over an injectable inventory/connection backend."""
    def __init__(self, backend: Backend | None = None) -> None:
        self.backend = backend if backend is not None else PyscardBackend()

    def list_readers(self) -> list[ReaderInfo]:
        """Return reader names, indices, and observed card presence."""
        return self.backend.list_readers()

    def available_profiles(self) -> list[tuple[str, str]]:
        """List supported overrides without accessing hardware."""
        return [(p.id, p.name) for p in PROFILES.values()]

    def connect(self, reader_index: int, profile_override: str | None = None) -> CardSession:
        """Connect only to a present reader after validating the requested profile."""
        if profile_override is not None and profile_override not in PROFILES:
            raise ValueError('Unknown card profile override.')
        reader = next((r for r in self.list_readers() if r.index == reader_index), None)
        if reader is None or not reader.card_present:
            raise CardRemoved('The selected reader or card is absent.')
        return self.backend.connect(reader, profile_override)

    def watch(self, callback: Callable[[list[ReaderInfo]], None]) -> Callable[[], None]:
        """Send initial inventory and changed inventories; unsubscribe is idempotent.

        Callbacks may run on pyscard monitor threads. GUI callers must marshal to Qt.
        """
        lock, stopped, previous = RLock(), False, None
        def refresh():
            nonlocal previous
            with lock:
                if stopped:
                    return
                current = self.list_readers()
                if current != previous:
                    previous = current
                    callback(list(current))
        stop_backend = self.backend.watch(refresh)
        try:
            refresh()
        except Exception:
            stop_backend()
            raise
        def unsubscribe():
            nonlocal stopped
            with lock:
                if not stopped:
                    stopped = True
                    stop_backend()
        return unsubscribe
