"""Serial card worker and the AppContext used by built-in and ops pages."""
from __future__ import annotations

import json
import importlib
import re
from copy import deepcopy
from pathlib import Path
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThread, QEventLoop, Signal, Slot, Qt

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import (
    AdmStatus, CardRemoved, CardService, CardSession, ChangeSet, Vault, VaultLocked,
    CardSecrets, Snapshot, ReaderInfo, CapabilityState,
)


class LazyVault:
    """Delay importing/opening the encrypted vault until an explicit vault action.

    Reading enabled/unlocked flags and constructing pages does not open any vault
    file. The ops page can use the ordinary Vault protocol to configure it.
    """
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.delegate: Vault | None = None

    @property
    def enabled(self) -> bool:
        return self.delegate.enabled if self.delegate else bool(self.ctx.settings().get('vault_enabled', False))

    @property
    def unlocked(self) -> bool:
        return bool(self.delegate and self.delegate.unlocked)

    def _open(self) -> Vault:
        if self.delegate is None:
            try:
                self.delegate = importlib.import_module('netlabs_sim_studio.vault').open_vault()
            except ModuleNotFoundError as exc:
                raise VaultLocked('Install the companion vault package to configure encrypted credentials.') from exc
        return self.delegate

    def _changed(self) -> None:
        self.ctx.settings()['vault_enabled'] = self.enabled
        self.ctx.settings()['vault_auto_lock_minutes'] = self.auto_lock_minutes
        self.ctx.save_settings()
        self.ctx.emit('vault', self)

    def set_enabled(self, on: bool, passphrase: str | None = None, *, wipe: bool = False) -> None:
        """Configure the encrypted vault after an explicit operator action."""
        self._open().set_enabled(on, passphrase, wipe=wipe)
        self._changed()

    def unlock(self, passphrase: str) -> None:
        """Unlock with an operator-supplied passphrase; never retain it here."""
        self._open().unlock(passphrase)
        self._changed()

    def lock(self) -> None:
        """Discard decrypted credentials in the underlying vault."""
        if self.delegate:
            self.delegate.lock()
        self.ctx.emit('vault', self)

    def get(self, iccid: str) -> CardSecrets | None:
        """Read only an explicitly unlocked vault."""
        if not self.enabled:
            return None
        if not self.unlocked:
            raise VaultLocked('Unlock the vault before loading credentials.')
        return self.delegate.get(iccid)

    def put(self, secrets: CardSecrets) -> None:
        """Save through the underlying encrypted vault."""
        if not self.enabled:
            return
        if not self.unlocked:
            raise VaultLocked('Unlock the vault before saving credentials.')
        self.delegate.put(secrets)
        self.ctx.emit('vault', self)

    def delete(self, iccid: str) -> None:
        """Delete a row only from an explicitly unlocked vault."""
        if not self.enabled:
            return
        if not self.unlocked:
            raise VaultLocked('Unlock the vault before deleting credentials.')
        self.delegate.delete(iccid)
        self.ctx.emit('vault', self)

    def list(self) -> list[str]:
        """List ICCIDs without implicitly opening or unlocking a vault."""
        return self.delegate.list() if self.unlocked else []

    @property
    def path(self) -> Path:
        return getattr(self.delegate, 'path', None) or paths.vault_file()

    @property
    def auto_lock_minutes(self) -> int:
        return getattr(self.delegate, 'auto_lock_minutes', self.ctx.settings().get('vault_auto_lock_minutes', 5))

    def set_auto_lock_minutes(self, minutes: int) -> None:
        self._open().set_auto_lock_minutes(minutes)
        self._changed()

    def put_many(self, entries, *, overwrite: bool = False) -> int:
        count = self._open().put_many(entries, overwrite=overwrite)
        self.ctx.emit('vault', self)
        return count

    def change_passphrase(self, old: str, new: str) -> None:
        self._open().change_passphrase(old, new)
        self._changed()

    def export_encrypted(self, destination: str | Path) -> Path:
        return self._open().export_encrypted(destination)

    def import_encrypted(self, source: str | Path, passphrase: str, *, overwrite: bool = False) -> None:
        self._open().import_encrypted(source, passphrase, overwrite=overwrite)
        self._changed()


class _Worker(QObject):
    finished = Signal(object, object, object)

    @Slot(object, object)
    def execute(self, token: object, fn: Callable[[], Any]) -> None:
        try:
            result = fn()
        except BaseException as exc:
            self.finished.emit(token, None, exc)
        else:
            self.finished.emit(token, result, None)


class Context(QObject):
    """AppContext implementation. Every submitted function runs on one serial thread.

    Tabs must put ALL session calls inside ``run``; ``session`` and ``snapshot``
    expose the current handle and cached data only. Event callbacks run on Qt's
    main thread. ``set_vault``/``emit`` are optional integration conveniences.
    """
    submitted = Signal(object, object)
    incoming = Signal(str, object)
    busy_changed = Signal(bool, str)
    notice = Signal(str, str)
    adm_requested = Signal()
    pending_changed = Signal(int)
    progress = Signal(int, int, str)

    def __init__(self, service: CardService, parent: QObject | None = None):
        super().__init__(parent)
        self.service = service
        self._session: CardSession | None = None
        self._snapshot: Snapshot | None = None
        self._vault: Vault = LazyVault(self)
        self._events: dict[str, list[Callable[..., None]]] = {}
        self._jobs: dict[int, tuple[Any, Any, str, int]] = {}
        self._counter = 0
        self._generation = 0
        self._settings: dict[str, Any] = {}
        self.pending = ChangeSet('Pending changes')
        self.applying = False
        self.readers: list[ReaderInfo] = []
        self.profiles: list[tuple[str, str]] = []
        self.capability_states: list[CapabilityState] = []
        self.adm = AdmStatus(False, None)
        self._unwatch: Callable[[], None] | None = None
        self._worker_unwatch: Callable[[], None] | None = None
        self._worker_sessions: list[CardSession] = []
        self._started = False
        self._closed = False
        try:
            self._settings = json.loads(paths.settings_file().read_text())
            if not isinstance(self._settings, dict):
                self._settings = {}
        except (OSError, ValueError):
            pass
        self._saved_settings = deepcopy(self._settings)
        self.worker_thread = QThread(self)
        self.worker_thread.setObjectName('Serial card worker')
        self.worker = _Worker()
        self.worker.moveToThread(self.worker_thread)
        self.submitted.connect(self.worker.execute, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.worker_thread.finished.connect(self.worker.deleteLater)
        self.incoming.connect(self._incoming, Qt.ConnectionType.QueuedConnection)
        self.worker_thread.start()

    def session(self) -> CardSession | None:
        """Return the current handle; call its methods only inside run()."""
        return self._session

    def snapshot(self) -> Snapshot | None:
        """Return the latest cached full card read."""
        return self._snapshot

    def vault(self) -> Vault:
        """Return the lazy vault protocol adapter."""
        return self._vault

    def set_vault(self, vault: Vault) -> None:
        """Install an ops-managed vault and broadcast its current state."""
        self._vault = vault
        self.emit('vault', vault)

    def settings(self) -> dict[str, Any]:
        """Return mutable non-secret preferences; call save_settings to persist."""
        return self._settings

    def save_settings(self) -> None:
        """Atomically persist non-secret preferences only."""
        sensitive = re.compile(r'(^|_)(k|key|ki|op|opc|op_opc|adm\d*|pin\d*|puk\d*|password|passphrase|secret|token)(_|$)', re.I)
        def clean(value):
            if isinstance(value, dict):
                return {key: clean(item) for key, item in value.items()
                        if not sensitive.search(str(key)) or str(key).endswith('_path')}
            if isinstance(value, list):
                return [clean(item) for item in value]
            return value
        dest = paths.settings_file()
        # Ops components persist their own preferences. Merge only fields this
        # context changed so an old GUI cache cannot overwrite those settings.
        try:
            merged = json.loads(dest.read_text())
            if not isinstance(merged, dict):
                merged = {}
        except (OSError, ValueError):
            merged = {}
        merged.update({key: value for key, value in self._settings.items()
                       if key not in self._saved_settings or value != self._saved_settings[key]})
        self._settings.clear()
        self._settings.update(clean(merged))
        temp = dest.with_suffix('.tmp')
        temp.write_text(json.dumps(clean(self._settings), indent=2))
        temp.chmod(0o600)
        temp.replace(dest)
        self._saved_settings = deepcopy(self._settings)
        self.emit('settings', self._settings)

    def subscribe(self, event: str, cb: Callable[..., None]) -> Callable[[], None]:
        """Subscribe a GUI-thread callback and return an unsubscribe function."""
        self._events.setdefault(event, []).append(cb)
        def unsubscribe():
            if cb in self._events.get(event, []):
                self._events[event].remove(cb)
        return unsubscribe

    def emit(self, event: str, value: Any) -> None:
        """Publish an AppContext event on the GUI thread, including worker-origin events."""
        if QThread.currentThread() != self.thread():
            self.incoming.emit(event, value)
            return
        for callback in tuple(self._events.get(event, [])):
            callback(value)

    def notify(self, text: str, level: str = 'info') -> None:
        """Show a non-modal message without logging its contents."""
        self.notice.emit(text, level)

    def request_adm(self) -> None:
        """Ask the shell to open the explicit ADM workflow."""
        self.adm_requested.emit()

    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
            on_error: Callable[[BaseException], None] | None = None, busy_text: str = '') -> None:
        """Queue work on the single card thread and deliver callbacks on the GUI thread."""
        if self._closed:
            return
        self._counter += 1
        self._jobs[self._counter] = (on_done, on_error, busy_text, self._generation)
        self.busy_changed.emit(True, next(iter(self._jobs.values()))[2] or 'Working…')
        self.submitted.emit(self._counter, fn)

    @Slot(object, object, object)
    def _complete(self, token, result, error):
        job = self._jobs.pop(token, None)
        if job is None or self._closed:
            return
        done, failed, _, generation = job
        if isinstance(error, CardRemoved) and generation == self._generation:
            self.drop_card()
        if error is not None:
            if failed:
                failed(error)
            else:
                if isinstance(error, ModuleNotFoundError):
                    self.notify(f'A required package is not installed ({error.name}). Install the companion package to use this feature.', 'warn')
                else:
                    self.notify(str(error), 'error')
        elif done:
            done(result)
        busy = bool(self._jobs)
        self.busy_changed.emit(busy, next(iter(self._jobs.values()))[2] if busy else '')

    def queue(self, changes: ChangeSet) -> None:
        """Stage writes by file/record, preserving the original baseline for review."""
        if self._session is None:
            self.notify('Connect a card before queuing changes.', 'warn')
            return
        # One pending write per file/record; preserve the original old value.
        for change in changes.changes:
            previous = next((c for c in self.pending.changes if (c.path, c.record) == (change.path, change.record)), None)
            if previous:
                change.old_raw, change.old_text = previous.old_raw, previous.old_text
                self.pending.changes.remove(previous)
            self.pending.changes.append(change)
        self.pending.warnings = list(dict.fromkeys(self.pending.warnings + changes.warnings))
        self.pending_changed.emit(len(self.pending.changes))
        self.notify(f'{len(changes.changes)} changes queued for review.')

    def start(self) -> None:
        """Discover readers and register the service watcher without touching GUI-thread I/O."""
        if self._started:
            return
        self._started = True
        def discover():
            readers, profiles = self.service.list_readers(), self.service.available_profiles()
            self._worker_unwatch = self.service.watch(lambda readers: self.incoming.emit('readers', readers))
            return readers, profiles, self._worker_unwatch
        def ready(result):
            self.readers, self.profiles, self._unwatch = result
            self.emit('profiles', self.profiles)
            self._incoming('readers', self.readers)
        self.run(discover, ready, busy_text='Finding readers…')

    @Slot(str, object)
    def _incoming(self, event, value):
        if self._closed:
            return
        if event == 'readers':
            self.readers = value
            if self._session and not any(r.index == self._session.info.reader.index and r.card_present for r in value):
                self.drop_card()
            self.emit('readers', value)
        else:
            self.emit(event, value)

    def connect_card(self, index: int, override: str | None = None) -> None:
        """Close the old session and connect using the selected profile."""
        self.drop_card()
        generation = self._generation
        def connect():
            session = self.service.connect(index, override)
            self._worker_sessions.append(session)
            try:
                return session, session.capabilities(), session.adm_status()
            except BaseException:
                self._close_session(session)
                raise
        def ready(result):
            session, capabilities, adm = result
            if generation != self._generation:
                self.run(lambda: self._close_session(session))
                return
            self._session, self.capability_states, self.adm = session, capabilities, adm
            self.emit('card', session.info)
            self.read_all()
        self.run(connect, ready, busy_text='Connecting card…')

    def read_all(self) -> None:
        """Read the connected card once and deliver progress and a cached snapshot."""
        session = self._session
        if session is None:
            return
        generation = self._generation
        def ready(snapshot):
            if generation == self._generation:
                self._snapshot = snapshot
                self.emit('snapshot', snapshot)
                self.notify(f'Read {len(snapshot.files)} files · ICCID {snapshot.iccid}')
        self.run(lambda: session.read_all(lambda n, total, path: self.progress.emit(n, total, path)), ready,
                 busy_text='Reading card files…')

    def drop_card(self) -> None:
        """Invalidate cached state and discard pending writes on card removal."""
        self._generation += 1
        previous, self._session = self._session, None
        self._snapshot = None
        self.capability_states = []
        self.adm = AdmStatus(False, None)
        self.pending = ChangeSet('Pending changes')
        self.pending_changed.emit(0)
        self.emit('card', None)
        if previous:
            self.notify('Card disconnected. Pending changes were cleared.', 'warn')
            self.run(lambda: self._close_session(previous), busy_text='Closing card session…')

    def _close_session(self, session: CardSession) -> None:
        # Called only on the serial worker. A session can become stale before
        # its GUI-thread connect callback is delivered; track it here as well.
        if session in self._worker_sessions:
            self._worker_sessions.remove(session)
            session.close()

    def shutdown(self) -> None:
        """Drain serial operations, close every acquired session, then stop the worker."""
        if self._closed:
            return
        def close():
            try:
                if self._worker_unwatch:
                    self._worker_unwatch()
            finally:
                try:
                    for session in list(self._worker_sessions):
                        try:
                            self._close_session(session)
                        except Exception:
                            # Continue closing the remaining acquired handles.
                            pass
                finally:
                    self.worker_thread.quit()
        loop = QEventLoop()
        self.worker_thread.finished.connect(loop.quit)
        self.run(close, busy_text='Closing…')
        self._closed = True
        if self.worker_thread.isRunning():
            loop.exec()
        self.worker_thread.finished.disconnect(loop.quit)
        self.worker_thread.wait()
        self._jobs.clear()
        self._events.clear()
        self._session = None
        self._snapshot = None
