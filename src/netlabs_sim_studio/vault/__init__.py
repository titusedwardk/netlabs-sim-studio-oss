"""Opt-in, authenticated encryption for card secrets.

Only the enabled flag and idle timeout live in settings.json. The encrypted
format is deliberately self-contained so backups never need a sidecar key.
"""
from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
import struct
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any
from collections.abc import Iterable
from contextlib import contextmanager
from collections.abc import Iterator

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import AdmFormat, CardSecrets, StudioError, VaultLocked

_MAGIC = b"NLSV\x01"
_N = 2**17
_MAX_SIZE = 32 * 1024 * 1024
_WINDOWS = sys.platform == "win32"


class VaultError(StudioError):
    """A vault file or its passphrase could not be used."""


def atomic_write(path: Path, data: bytes) -> None:
    """Replace a private file atomically and flush its contents and directory."""
    path.parent.mkdir(parents=True, exist_ok=True, **({} if _WINDOWS else {'mode': 0o700}))
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if not _WINDOWS:
                os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        if not _WINDOWS and hasattr(os, "O_DIRECTORY"):
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _settings() -> dict[str, Any]:
    path = paths.settings_file()
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, OSError) as exc:
        raise VaultError("Settings could not be read; repair settings.json before changing the vault.") from exc


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Serialize writers using a stable sidecar, never the replaced file itself."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True, **({} if _WINDOWS else {'mode': 0o700}))
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, **({} if _WINDOWS else {'mode': 0o600}))
    try:
        if not _WINDOWS:
            os.fchmod(fd, 0o600)
        _lock_descriptor(fd)
        try:
            yield
        finally:
            _lock_descriptor(fd, unlock=True)
    finally:
        os.close(fd)


def _lock_descriptor(fd: int, *, unlock: bool = False) -> None:
    """Block until the sidecar is locked; release the same byte on Windows."""
    if _WINDOWS:
        import msvcrt

        # Windows permits locking beyond EOF. Lock before materialising the
        # byte, so two creators cannot race a write against an acquired lock.
        os.lseek(fd, 0, os.SEEK_SET)
        if unlock:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            return
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                time.sleep(0.05)
            else:
                break
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN if unlock else fcntl.LOCK_EX)


def _save_settings(**updates: Any) -> None:
    with _file_lock(paths.settings_file()):
        current = _settings()
        current.update(updates)
        atomic_write(paths.settings_file(), json.dumps(current, indent=2).encode())


def _derive(passphrase: str, salt: bytes) -> bytes:
    if not passphrase:
        raise VaultError("Enter a non-empty vault passphrase.")
    return Scrypt(salt=salt, length=32, n=_N, r=8, p=1).derive(passphrase.encode("utf-8"))


def _file_bytes(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_SIZE + 1)
        if len(data) > _MAX_SIZE:
            raise VaultError("The encrypted vault exceeds the supported file size.")
        return data
    except OSError:
        raise VaultError("The encrypted vault file could not be read.") from None


def _read(path: Path, passphrase: str, *, data: bytes | None = None) -> tuple[bytes, dict[str, Any], dict[str, CardSecrets]]:
    try:
        if (len(data) if data is not None else path.stat().st_size) > _MAX_SIZE:
            raise ValueError
        data = _file_bytes(path) if data is None else data
        if not data.startswith(_MAGIC):
            raise ValueError
        length = struct.unpack(">I", data[5:9])[0]
        if not 1 <= length <= 1024:
            raise ValueError
        aad = data[:9 + length]
        header = json.loads(data[9:9 + length])
        if (header["version"], header["kdf"], header["n"], header["r"], header["p"]) != (1, "scrypt", _N, 8, 1):
            raise ValueError
        salt, nonce = bytes.fromhex(header["salt"]), bytes.fromhex(header["nonce"])
        if len(salt) != 16 or len(nonce) != 12:
            raise ValueError
        key = _derive(passphrase, salt)
        payload = json.loads(AESGCM(key).decrypt(nonce, data[9 + length:], aad))
        if payload["version"] != 1 or not isinstance(payload["entries"], dict):
            raise ValueError
        entries = {}
        for iccid, item in payload["entries"].items():
            item = dict(item)
            if item.get("adm_format") is not None:
                item["adm_format"] = AdmFormat(item["adm_format"])
            entry = CardSecrets(**item)
            if entry.iccid != iccid or not iccid.isdigit():
                raise ValueError
            entries[iccid] = entry
        return key, header, entries
    except (OSError, ValueError, KeyError, TypeError, struct.error, InvalidTag) as exc:
        raise VaultError("The passphrase is incorrect or the encrypted vault is damaged or unsupported.") from exc


class EncryptedVault:
    """Implementation of :class:`api.Vault`, plus encrypted backup operations.

    A daemon timer clears decrypted state after idle time, independently of Qt.
    Auto-lock is also checked on access; GUI hosts can poll ``unlocked`` to
    clear their displayed fields after an automatic lock.
    Python cannot guarantee erasure of all temporary interpreter copies.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._key: bytearray | None = None
        self._header: dict[str, Any] = {}
        self._entries: dict[str, CardSecrets] = {}
        self._last_used = 0.0
        self._fingerprint: bytes | None = None
        self._mutex = threading.RLock()
        self._idle_timer: threading.Timer | None = None

    @property
    def enabled(self) -> bool:
        """Read the shared plain toggle without decrypting the vault."""
        return _settings().get("vault_enabled", False) is True

    @property
    def auto_lock_minutes(self) -> int:
        """Idle timeout; zero explicitly disables automatic locking."""
        value = _settings().get("vault_auto_lock_minutes", 5)
        return value if type(value) is int and 0 <= value <= 1440 else 5

    def set_auto_lock_minutes(self, minutes: int) -> None:
        """Persist the idle timeout without replacing unrelated settings."""
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= 1440:
            raise VaultError("Auto-lock must be between 0 and 1440 minutes (0 means never).")
        with self._mutex:
            _save_settings(vault_auto_lock_minutes=minutes)
            self._arm_idle_timer()

    def _arm_idle_timer(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        minutes = self.auto_lock_minutes
        if self._key is not None and minutes:
            delay = max(0.001, self._last_used + minutes * 60 - time.monotonic())
            self._idle_timer = threading.Timer(delay, self._idle_expired)
            self._idle_timer.daemon = True
            self._idle_timer.start()

    def _idle_expired(self) -> None:
        with self._mutex:
            try:
                if not self.unlocked:
                    return
                # Access since the previous deadline extends the idle window.
                self._arm_idle_timer()
            except (StudioError, OSError):
                self.lock()  # Fail closed if settings become unreadable.

    @property
    def unlocked(self) -> bool:
        """Check enabled/idle state without extending the idle deadline."""
        with self._mutex:
            if not self.enabled:
                self.lock()
            minutes = self.auto_lock_minutes
            if self._key is not None and minutes and time.monotonic() - self._last_used >= minutes * 60:
                self.lock()
            return self._key is not None

    def _require(self) -> None:
        if not self.unlocked:
            raise VaultLocked("The vault is locked. Unlock it with your passphrase first.")
        self._last_used = time.monotonic()

    def _write(self) -> None:
        with _file_lock(self.path):
            self._write_locked()

    def _write_locked(self) -> None:
        assert self._key is not None
        if self.path.exists() and (self._fingerprint is None or
                                  hashlib.sha256(_file_bytes(self.path)).digest() != self._fingerprint):
            raise VaultError("The vault changed in another process. Lock and unlock it before editing again.")
        if not self.path.exists() and self._fingerprint is not None:
            raise VaultError("The vault file was removed. Lock it and check its location before editing again.")
        header = dict(self._header, nonce=os.urandom(12).hex())
        encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
        aad = _MAGIC + struct.pack(">I", len(encoded)) + encoded
        payload = json.dumps({"version": 1, "entries": {k: asdict(v) for k, v in self._entries.items()}},
                             separators=(",", ":")).encode()
        data = aad + AESGCM(bytes(self._key)).encrypt(bytes.fromhex(header["nonce"]), payload, aad)
        if len(data) > _MAX_SIZE:
            raise VaultError("The encrypted vault exceeds the supported file size.")
        atomic_write(self.path, data)
        self._header = header
        self._fingerprint = hashlib.sha256(data).digest()

    def set_enabled(self, on: bool, passphrase: str | None = None, *, wipe: bool = False) -> None:
        """Enable with authentication, or lock and disable while retaining the file."""
        with self._mutex:
            if not on:
                self.lock()
                _save_settings(vault_enabled=False)
                if wipe:
                    with _file_lock(self.path):
                        self.path.unlink(missing_ok=True)
                return
            if passphrase is None:
                raise VaultError("Enter your vault passphrase to enable the vault.")
            self.lock()
            if self.path.exists():
                data = _file_bytes(self.path)
                key, header, entries = _read(self.path, passphrase, data=data)
                fingerprint = hashlib.sha256(data).digest()
            else:
                salt = os.urandom(16)
                key = _derive(passphrase, salt)
                header = {"version": 1, "kdf": "scrypt", "n": _N, "r": 8, "p": 1, "salt": salt.hex()}
                entries = {}
                fingerprint = None
            self.lock()
            self._key, self._header, self._entries = bytearray(key), header, entries
            self._fingerprint = fingerprint
            self._last_used = time.monotonic()
            try:
                if not self.path.exists():
                    self._write()
                _save_settings(vault_enabled=True)
                self._arm_idle_timer()
            except BaseException:
                self.lock()
                raise

    def unlock(self, passphrase: str) -> None:
        """Authenticate an enabled vault; a failed attempt locks existing state."""
        with self._mutex:
            self.lock()
            if not self.enabled:
                raise VaultError("The vault is disabled. Turn it on first.")
            data = _file_bytes(self.path)
            key, self._header, self._entries = _read(self.path, passphrase, data=data)
            self._key = bytearray(key)
            self._fingerprint = hashlib.sha256(data).digest()
            self._last_used = time.monotonic()
            self._arm_idle_timer()

    def lock(self) -> None:
        """Drop decrypted entries and overwrite the retained key buffer."""
        with self._mutex:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            if self._key is not None:
                self._key[:] = b"\0" * len(self._key)
            self._key = None
            self._entries = {}
            self._header = {}
            self._fingerprint = None

    def get(self, iccid: str) -> CardSecrets | None:
        """Return an independent entry copy; disabled vaults return None."""
        with self._mutex:
            if not self.enabled:
                self.lock()
                return None
            self._require()
            return copy.deepcopy(self._entries.get(iccid))

    def put(self, secrets: CardSecrets) -> None:
        """Atomically save one entry, or do nothing while disabled."""
        with self._mutex:
            if not self.enabled:
                self.lock()
                return
            self._require()
            if not secrets.iccid.isascii() or not secrets.iccid.isdigit():
                raise VaultError("The entry needs a numeric ICCID.")
            previous = self._entries.copy()
            self._entries[secrets.iccid] = copy.deepcopy(secrets)
            try:
                self._write()
            except BaseException:
                self._entries = previous
                raise

    def delete(self, iccid: str) -> None:
        """Atomically remove an entry, requiring an enabled vault to be unlocked."""
        with self._mutex:
            if not self.enabled:
                self.lock()
                return
            self._require()
            previous = self._entries.copy()
            self._entries.pop(iccid, None)
            try:
                self._write()
            except BaseException:
                self._entries = previous
                raise

    def put_many(self, entries: Iterable[CardSecrets], *, overwrite: bool = False) -> int:
        """Import a complete validated collection with one atomic vault write."""
        with self._mutex:
            self._require()
            values = list(entries)
            if len({entry.iccid for entry in values}) != len(values):
                raise VaultError("The import contains duplicate ICCIDs.")
            if any(not entry.iccid.isascii() or not entry.iccid.isdigit() for entry in values):
                raise VaultError("Every imported entry needs a numeric ICCID.")
            if not overwrite and any(entry.iccid in self._entries for entry in values):
                raise VaultError("The import contains existing ICCIDs. Confirm replacement before importing.")
            previous = self._entries.copy()
            self._entries.update({entry.iccid: copy.deepcopy(entry) for entry in values})
            try:
                self._write()
            except BaseException:
                self._entries = previous
                raise
            return len(values)

    def list(self) -> list[str]:
        """List sorted ICCIDs without returning the secret entries."""
        with self._mutex:
            if not self.enabled:
                self.lock()
                return []
            self._require()
            return sorted(self._entries)

    def change_passphrase(self, old: str, new: str) -> None:
        """Re-authenticate and atomically re-encrypt with a fresh salt and key."""
        with self._mutex:
            self.unlock(old)
            salt = os.urandom(16)
            key = _derive(new, salt)
            assert self._key is not None
            self._key[:] = b"\0" * len(self._key)
            self._key = bytearray(key)
            self._header["salt"] = salt.hex()
            try:
                self._write()
            except BaseException:
                self.lock()
                raise

    def export_encrypted(self, destination: str | Path) -> Path:
        """Copy only ciphertext into a private, atomic backup file."""
        destination = Path(destination)
        if destination.resolve() == self.path.resolve():
            raise VaultError("Choose a backup path different from the active vault.")
        if not self.path.exists():
            raise VaultError("There is no encrypted vault to export.")
        data = _file_bytes(self.path)
        if not data.startswith(_MAGIC):
            raise VaultError("The active vault is not a supported encrypted file.")
        atomic_write(destination, data)
        return destination

    def import_encrypted(self, source: str | Path, passphrase: str, *, overwrite: bool = False) -> None:
        """Validate an encrypted backup before replacing the vault; leave it locked."""
        with self._mutex:
            if self.path.exists() and not overwrite:
                raise VaultError("A vault already exists. Confirm replacement before importing.")
            source = Path(source)
            data = _file_bytes(source)
            _read(source, passphrase, data=data)
            with _file_lock(self.path):
                if self.path.exists() and not overwrite:
                    raise VaultError("A vault already exists. Confirm replacement before importing.")
                atomic_write(self.path, data)
            self.lock()


def open_vault(path: str | Path | None = None) -> EncryptedVault:
    """Open a locked vault handle without reading any encrypted contents."""
    return EncryptedVault(Path(path) if path is not None else paths.vault_file())
