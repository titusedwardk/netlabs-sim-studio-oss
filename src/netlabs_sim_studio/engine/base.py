"""Shared card safety policy for both PC/SC and in-memory sessions."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from functools import wraps
from threading import RLock
from time import time
from typing import Callable, Iterator, TypeVar, cast
import re

from netlabs_sim_studio.api import (
    AdmBlocked, AdmConfirmationRequired, AdmFailed, AdmFormat, AdmStatus, ApduLogEntry,
    ApplyResult, AuthResponse, Capability, CapabilityState, CardInfo, CardRemoved,
    Change, ChangeSet, ConfirmationRequired, FileValue, NotAllowed, PinRef, PinStatus, Snapshot,
)
from . import adm, audit, pins, snapshot as snapshots
from .io import CardIO, CardIOError, FileInfo
from .profiles import PROFILES
from .profiles.base import Profile, capability_for, is_secret, update_rule
from .storage import json_safe
from .sw import describe


F = TypeVar('F', bound=Callable)


def serialized(fn: F) -> F:
    """Keep selection, verification, read-back and trace context on one logical channel."""
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            self._ensure_open()
            return fn(self, *args, **kwargs)
    return cast(F, wrapped)


def _hex(value: str) -> str:
    if not value or not re.fullmatch(r'(?:[0-9a-fA-F]{2})+', value):
        raise ValueError('File content must be a non-empty, even-length hexadecimal string.')
    return value.lower()


class BaseSession:
    """Implement CardSession policy on an injected CardIO, without Qt or hardware imports."""

    def __init__(self, io: CardIO, info: CardInfo, profile: Profile | None = None) -> None:
        self.info = info
        self._io = io
        self.profile = profile or PROFILES[info.profile_id]
        self._lock = RLock()
        self._closed = False
        self._notifying = False
        self._secret_context = False
        self._secret_paths: set[str] = set()
        self._log: list[ApduLogEntry] = []
        self._subscribers: list[Callable[[ApduLogEntry], None]] = []
        self._metadata: dict[str, FileInfo | None] = {}
        self._adm_verified = False
        self._known_format = adm.known_format(info.iccid)
        self._pins = {ref: PinStatus(ref, None, False, None) for ref in PinRef}
        self._pre_snapshot: str | None = None
        self._selection_base = 'MF'
        self._selection_commands: list[str] = []
        self._raw_log_unknown = False
        io.set_trace(self._trace)

    def _select(self, path: str) -> FileInfo:
        # A failed multi-step SELECT can still have changed the card's selection.
        self._raw_log_unknown = True
        meta = self._io.select(path)
        self._selection_base, self._selection_commands = path, []
        self._raw_log_unknown = False
        return meta

    def _ensure_open(self) -> None:
        if self._notifying:
            raise NotAllowed('Card operations cannot run inside an APDU log callback.')
        if self._closed:
            raise CardRemoved('The card session is closed.')

    @contextmanager
    def _sensitive(self, secret: bool = True) -> Iterator[None]:
        previous = self._secret_context
        self._secret_context = previous or secret
        try:
            yield
        finally:
            self._secret_context = previous

    def _trace(self, command: str, response: str, sw: str) -> None:
        ins = command[2:4].lower()
        # SELECT contains file identifiers and FCP metadata, never credential bytes.
        # Empty VERIFY is a retry-counter query and contains no credential either.
        credential = ins in ('20', '24', '26', '28', '2c', '88', '82') and len(command) > 8
        standard_select = command[:2] == '00' and ins == 'a4'
        masked = not standard_select and (self._secret_context or credential)
        # For masked commands retain only the APDU header/Lc, never data or Le.
        safe_command = command[:10].upper() + (' **' if len(command) > 10 else '') if masked else command.upper()
        entry = ApduLogEntry(time(), safe_command, '**' if masked and response else response.lower(),
                             sw.lower(), describe(sw), masked)
        self._log.append(entry)
        self._notifying = True
        try:
            for cb in tuple(self._subscribers):
                try:
                    cb(replace(entry))
                except Exception:
                    # A UI logger must never interrupt an on-card operation or prompt a retry.
                    continue
        finally:
            self._notifying = False

    def _raw_log_secret(self, command: str) -> bool:
        """Classify raw traffic for logging only; unknown selections stay masked.

        Never infer public content from a numeric FID alone: proprietary files and
        logical channels can reuse identifiers. The policy's symbolic selection is
        safe only until a raw SELECT or vendor command changes that context.
        """
        if command[:2] != '00':
            return True
        if command[2:4] == 'a4':
            return False
        if command[2:4] not in ('b0', 'b2', 'd6', 'dc', 'f2'):
            return True
        # Short-file identifiers select an EF independently of the current path.
        if command[2:4] in ('b0', 'd6') and int(command[4:6], 16) & 0x80:
            return True
        if command[2:4] in ('b2', 'dc') and int(command[6:8], 16) & 0xf8:
            return True
        return (self._raw_log_unknown or bool(self._selection_commands) or is_secret(self._selection_base)
                or self._selection_base in self._secret_paths)

    @serialized
    def file_info(self, path: str) -> FileInfo | None:
        """Return cached SELECT metadata; failures mean unknown/absent, never permission."""
        if path not in self._metadata:
            with self._sensitive(is_secret(path)):
                try:
                    self._metadata[path] = self._select(path)
                except CardIOError:
                    self._metadata[path] = None
        meta = self._metadata[path]
        return replace(meta, access=dict(meta.access)) if meta is not None else None

    @serialized
    def capabilities(self) -> list[CapabilityState]:
        """Combine profile facts with file presence and readable ARR conditions."""
        return self.profile.capabilities(self)

    @serialized
    def list_tree(self) -> list[str]:
        """Return model-known paths; this does not claim that all EFs are present."""
        return self._io.list_tree()

    @serialized
    def read_file(self, path: str) -> FileValue:
        """Read one EF. Secret EFs require verified ADM and are explicitly flagged."""
        secret = is_secret(path) or path in self._secret_paths
        if secret and not self._adm_verified:
            raise NotAllowed('Verify ADM before explicitly reading a secret file.')
        result = FileValue(path, secret=secret)
        with self._sensitive(secret):
            try:
                meta = self._select(path)
                self._metadata[path] = meta
                result.structure, result.access, result.size = meta.structure, dict(meta.access), meta.size
                if meta.structure == 'transparent':
                    result.raw = self._io.read_binary().lower()
                    try:
                        result.decoded = json_safe(self._io.decode(result.raw))
                    except Exception:
                        result.decoded = {'decode_error': 'pySim could not decode this file.'}
                elif meta.structure in ('linear_fixed', 'cyclic'):
                    result.records, decoded = [], []
                    for record in range(1, meta.record_count + 1):
                        raw = self._io.read_record(record).lower()
                        result.records.append(raw)
                        try:
                            decoded.append(json_safe(self._io.decode(raw, record)))
                        except Exception:
                            decoded.append({'decode_error': 'pySim could not decode this record.'})
                    result.decoded = decoded
                elif meta.structure != 'df':
                    raise NotAllowed('This file structure is not supported for reading.')
                result.sw = '9000'
            except CardIOError as exc:
                result.sw, result.error = exc.sw, str(exc)
            except NotAllowed as exc:
                result.error = str(exc)
        return result

    @serialized
    def read_all(self, progress: Callable[[int, int, str], None] | None = None) -> Snapshot:
        """Read public files and SELECT-only presence metadata for proprietary secret EFs."""
        files = {}
        paths = self.profile.read_paths()
        for index, path in enumerate(paths, 1):
            if is_secret(path) or path in self._secret_paths:
                value = FileValue(path, secret=True)
                with self._sensitive():
                    try:
                        meta = self._select(path)
                        self._metadata[path] = meta
                        value.structure, value.access, value.size = meta.structure, dict(meta.access), meta.size
                        value.sw = '9000'
                    except CardIOError as exc:
                        value.sw, value.error = exc.sw, str(exc)
                files[path] = value
            else:
                files[path] = self.read_file(path)
            if progress:
                progress(index, len(paths), path)
        return Snapshot(self.info.iccid or 'unknown', self.info.profile_id, self.info.atr,
                        datetime.now(timezone.utc).isoformat(), '0.1.0', files)

    @serialized
    def adm_status(self) -> AdmStatus:
        """Query retries with one empty raw VERIFY; an unknown count stays unknown."""
        self._select('MF')
        _, sw = self._io.transmit('0020000a')
        count = adm.remaining(sw)
        return AdmStatus(self._adm_verified, count, sw == '6983' or count == 0, self._known_format)

    def adm_apdu_preview(self, adm_value: str, fmt: AdmFormat) -> str:
        """Validate the chosen format and show only masked ADM bytes."""
        return adm.preview(adm_value, fmt)

    @serialized
    def verify_adm(self, adm_value: str, fmt: AdmFormat, *, confirmed: bool = False) -> AdmStatus:
        """Send at most one credential VERIFY; never retry or alter ASCII silently."""
        fmt = AdmFormat(fmt)
        encoded = adm.encode(adm_value, fmt)
        status = self.adm_status()
        if status.blocked:
            raise AdmBlocked('ADM is blocked; no verification was attempted.')
        if (status.remaining is None or status.remaining <= 3) and not confirmed:
            raise AdmConfirmationRequired('ADM attempts are unknown or low; explicit confirmation is required.')
        self._adm_verified = False
        _, sw = self._io.transmit('0020000a08' + encoded.hex())
        if sw == '6983':
            raise AdmBlocked('ADM is blocked.')
        count = adm.remaining(sw)
        if sw != '9000':
            raise AdmFailed(f'ADM verification failed: {describe(sw)} ({sw.upper()}).', count)
        self._adm_verified, self._known_format = True, fmt
        # Persisting a format must not turn a successful credential attempt into an apparent failure.
        try:
            adm.remember(self.info.iccid, fmt)
        except OSError:
            pass
        return AdmStatus(True, None, False, fmt)

    @serialized
    def pin_status(self, ref: PinRef) -> PinStatus:
        """Query PIN retries without supplying a credential; enable state may be unknown."""
        ref = PinRef(ref)
        self._select('MF/ADF.USIM' if 'ADF.USIM' in self.info.applications else 'MF')
        _, sw = self._io.transmit(pins.command('20', ref))
        old = self._pins[ref]
        status = PinStatus(ref, old.enabled, old.verified, 0 if sw == '6983' else adm.remaining(sw), old.puk_remaining)
        self._pins[ref] = status
        return replace(status)

    def _pin_operation(self, ins: str, ref: PinRef, payload: str) -> PinStatus:
        ref = PinRef(ref)
        self._select('MF/ADF.USIM' if 'ADF.USIM' in self.info.applications else 'MF')
        _, sw = self._io.transmit(pins.command(ins, ref, payload))
        old = self._pins[ref]
        if sw != '9000':
            self._pins[ref] = (replace(old, verified=False, puk_remaining=adm.remaining(sw)) if ins == '2c'
                               else replace(old, verified=False, remaining=adm.remaining(sw)))
            raise CardIOError(sw)
        status = replace(old, verified=True, remaining=None)
        if ins in ('26', '28'):
            status.enabled = ins == '28'
        self._pins[ref] = status
        return replace(status)

    @serialized
    def verify_pin(self, ref: PinRef, pin: str) -> PinStatus:
        """Verify a PIN once, with masked command and response logging."""
        return self._pin_operation('20', ref, pins.encode(pin))

    @serialized
    def change_pin(self, ref: PinRef, old: str, new: str) -> PinStatus:
        """Change a PIN once; both old and new values stay out of all logs."""
        return self._pin_operation('24', ref, pins.encode(old) + pins.encode(new))

    @serialized
    def set_pin_enabled(self, ref: PinRef, pin: str, enabled: bool) -> PinStatus:
        """Enable or disable a PIN using a single masked credential command."""
        return self._pin_operation('28' if enabled else '26', ref, pins.encode(pin))

    @serialized
    def unblock_pin(self, ref: PinRef, puk: str, new_pin: str) -> PinStatus:
        """Unblock a PIN once using the supplied PUK and replacement PIN."""
        return self._pin_operation('2c', ref, pins.encode(puk, puk=True) + pins.encode(new_pin))

    def _check_write(self, change: Change, states: dict[Capability, CapabilityState]) -> None:
        capability = capability_for(change.path)
        if capability is None:
            raise NotAllowed('This file has no supported write policy.')
        required = {capability, change.requires} - {None}
        if capability == Capability.WRITE_AUTH_KEYS:
            required.add(Capability.SELECT_ALGORITHM)
        for cap in required:
            state = states[cap]
            if not state.available:
                raise NotAllowed(state.reason)
        meta = self.file_info(change.path)
        if meta is None:
            raise NotAllowed('The target file is absent or cannot be selected.')
        rule = update_rule(meta.access)
        if rule not in ('ALW', 'ALWAYS', 'ADM', 'ADM1', 'PIN1', 'PIN2', 'UPIN', 'UNKNOWN'):
            raise NotAllowed('The file access rule does not permit this update.')
        if rule == 'UNKNOWN' and self.profile.id == 'generic':
            raise NotAllowed('The file ARR update rule is unknown.')
        if rule in ('PIN1', 'PIN2', 'UPIN'):
            if not self._pins[PinRef(rule.lower())].verified:
                raise NotAllowed(f'Verify {rule} before writing this file.')
        elif rule not in ('ALW', 'ALWAYS') and not self._adm_verified:
            raise NotAllowed('Verify ADM before writing this file.')
        if (change.secret or is_secret(change.path)) and not self._adm_verified:
            raise NotAllowed('Verify ADM before writing secret material.')
        try:
            raw = _hex(change.new_raw)
            if change.old_raw is not None:
                _hex(change.old_raw)
        except ValueError as exc:
            raise NotAllowed(str(exc)) from None
        if meta.structure == 'transparent':
            if change.record is not None or len(raw) != meta.size * 2:
                raise NotAllowed('A transparent update must replace the complete file at its current length.')
        elif meta.structure in ('linear_fixed', 'cyclic'):
            if (change.record is None or not 1 <= change.record <= meta.record_count
                    or len(raw) != meta.record_len * 2):
                raise NotAllowed('A record update needs a valid 1-based record and its complete current length.')
        else:
            raise NotAllowed('Only existing transparent and record EFs can be updated.')
        if change.path.endswith('/EF.UST') and not self.info.has_df_5gs:
            data = bytes.fromhex(raw)
            if len(data) > 15 and data[15] & 0x1e:
                raise NotAllowed('UST services 122–125 must stay off because DF.5GS files are absent.')

    def _current(self, change: Change) -> str:
        self._select(change.path)
        return (self._io.read_binary() if change.record is None else self._io.read_record(change.record)).lower()

    @serialized
    def apply(self, changes: ChangeSet, *, confirmed: bool = False) -> ApplyResult:
        """Confirm, gate, snapshot, compare, write once, read back, audit; stop on first failure."""
        if not confirmed:
            raise ConfirmationRequired('Review the changes and explicitly confirm before applying them.')
        result = ApplyResult(True, pre_snapshot_path=self._pre_snapshot)
        # Freeze caller-owned mutable changes before performing card I/O.
        pending = [replace(change) for change in changes.changes]
        if not pending:
            result.verified = True
            return result
        try:
            states = {state.capability: state for state in self.capabilities()}
        except Exception:
            return ApplyResult(False, failed=pending[0],
                               error='Could not determine card capabilities; no changes were applied.',
                               pre_snapshot_path=self._pre_snapshot)
        for change in pending:
            written = False
            attempted = False
            previous = None
            try:
                self._check_write(change, states)
                if not self.info.iccid:
                    raise NotAllowed('A readable ICCID is required before writing and saving a recovery snapshot.')
                if change.secret:
                    self._secret_paths.add(change.path)
                with self._sensitive(change.secret or is_secret(change.path)):
                    previous = self._current(change)
                    if change.old_raw is not None and previous != change.old_raw.lower():
                        raise NotAllowed('Card changed since snapshot; read the card again before applying this change.')
                    if self._pre_snapshot is None:
                        self._pre_snapshot = str(snapshots.save(self.read_all()))
                        result.pre_snapshot_path = self._pre_snapshot
                        previous = self._current(change)
                        if change.old_raw is not None and previous != change.old_raw.lower():
                            raise NotAllowed('Card changed since snapshot; no write was attempted.')
                    # Read-back is part of this same serialized transaction.
                    attempted = True
                    if change.record is None:
                        self._io.update_binary(change.new_raw.lower())
                    else:
                        self._io.update_record(change.record, change.new_raw.lower())
                    written = True
                    if self._current(change) != change.new_raw.lower():
                        raise NotAllowed('Read-back verification failed; the card value does not match the change.')
                    audit.append(self.info.iccid, change, previous)
                    result.applied.append(change)
            except Exception as exc:
                result.ok, result.failed = False, change
                # Never display arbitrary adapter exception strings: they can contain APDU data.
                if isinstance(exc, (NotAllowed, CardIOError)):
                    result.error = str(exc)
                elif isinstance(exc, OSError):
                    result.error = 'Recovery snapshot or audit could not be saved; application stopped.'
                else:
                    result.error = 'Card operation failed; application stopped.'
                if attempted:
                    if not written:
                        result.error = 'Write failed or may be partial; application stopped. ' + result.error
                    try:
                        audit.append(self.info.iccid or '', change, previous,
                                     outcome='verification_or_audit_failed' if written else 'write_failed_or_partial')
                    except OSError:
                        pass
                return result
        result.verified = True
        return result

    @serialized
    def restore_plan(self, snapshot: Snapshot) -> ChangeSet:
        """Build changes for differing, writable non-secret EFs on the same card."""
        if snapshot.iccid != self.info.iccid:
            raise NotAllowed('This snapshot belongs to a different ICCID.')
        result = ChangeSet('Restore snapshot')
        states = {s.capability: s for s in self.capabilities()}
        for path, saved in snapshot.files.items():
            cap = capability_for(path)
            if saved.error or saved.secret or is_secret(path) or is_secret(saved.path) or path in self._secret_paths or cap is None or not states[cap].available:
                continue
            meta = self.file_info(path)
            if meta is None or update_rule(meta.access) not in ('ALW', 'ALWAYS', 'ADM', 'ADM1', 'PIN1', 'PIN2', 'UPIN'):
                continue
            current = self.read_file(path)
            if current.error:
                continue
            if saved.raw is not None and current.raw is not None and saved.raw != current.raw:
                result.changes.append(Change(path, saved.raw, current.raw, description='Restore saved file', requires=cap))
            elif saved.records is not None and current.records is not None:
                for record, (old, new) in enumerate(zip(current.records, saved.records, strict=False), 1):
                    if old != new:
                        result.changes.append(Change(path, new, old, record, 'Restore saved record', requires=cap))
        return result

    @serialized
    def authenticate(self, rand: bytes, autn: bytes, app: str = 'USIM') -> AuthResponse:
        """Perform one 3G-context AUTHENTICATE and parse DB/DC authentication responses."""
        if len(rand) != 16 or len(autn) != 16:
            raise ValueError('RAND and AUTN must each contain exactly 16 bytes.')
        if app.upper() not in ('USIM', 'ISIM'):
            raise ValueError('Authentication application must be USIM or ISIM.')
        target = 'ADF.' + app.upper()
        if target not in self.info.applications:
            raise NotAllowed('The selected authentication application is absent.')
        with self._sensitive():
            self._select('MF/' + target)
            raw, sw = self._io.transmit('008800812210' + rand.hex() + '10' + autn.hex())
        if sw == '9862':
            return AuthResponse(sw, 'mac_failure', error=describe(sw))
        if sw != '9000':
            return AuthResponse(sw, 'error', error=describe(sw))
        try:
            data = bytes.fromhex(raw)
            tag, offset = data[0], 1
            values = []
            while offset < len(data):
                size = data[offset]
                offset += 1
                if offset + size > len(data):
                    raise ValueError
                values.append(data[offset:offset + size].hex())
                offset += size
            if tag == 0xdc and len(values) == 1 and len(values[0]) == 28:
                return AuthResponse(sw, 'sync_failure', auts=values[0])
            if (tag == 0xdb and len(values) in (3, 4) and 8 <= len(values[0]) <= 64
                    and len(values[1]) == len(values[2]) and len(values[1]) in (32, 64)
                    and (len(values) == 3 or len(values[3]) == 16)):
                return AuthResponse(sw, 'success', res=values[0], ck=values[1], ik=values[2],
                                    kc=values[3] if len(values) == 4 else None)
        except (ValueError, IndexError):
            pass
        return AuthResponse(sw, 'error', error='Malformed authentication response.')

    @serialized
    def send_apdu(self, apdu_hex: str) -> tuple[str, str]:
        """Expert read-only console. State-changing/security APDUs must use policy methods.

        Raw reads require ADM because numeric SELECT paths cannot reliably identify key EFs.
        Public symbolic selections are readable in the log; unknown raw selections
        are conservatively masked. Authorization is independent of log visibility.
        """
        command = _hex(''.join(apdu_hex.split()))
        if len(command) < 8 or command[:2] != '00' or command[2:4] not in ('a4', 'b0', 'b2', 'c0', 'ca', 'f2'):
            raise NotAllowed('The raw console permits basic-channel read-only APDUs only; use the confirmed policy operations for changes.')
        if command[2:4] != 'a4' and not self._adm_verified:
            raise NotAllowed('Verify ADM before raw reads; numeric file selections may contain secret material.')
        if command[2:4] == 'a4':
            self._raw_log_unknown = True
        with self._sensitive(self._raw_log_secret(command)):
            result = self._io.transmit(command)
        if command[2:4] == 'a4' and result[1].lower() == '9000':
            self._selection_commands.append(command)
        return result

    @serialized
    def send_apdu_unrestricted(self, apdu_hex: str, *, confirmed: bool) -> tuple[str, str]:
        """Send exactly once after explicit acknowledgement, with snapshot and masked audit.

        Unknown/vendor instructions are conservatively considered mutating and
        masked. Unknown numeric and logical-channel selections also stay masked.
        SW 61xx/6Cxx is returned as-is; the operator controls follow-ups.
        """
        if not confirmed:
            raise ConfirmationRequired('Unlock unrestricted APDU mode before sending this command.')
        command = _hex(''.join(apdu_hex.split()))
        if len(command) < 8 or len(command) > 131088:
            raise ValueError('Enter a complete APDU of at least four bytes.')
        # A vendor CLA can assign different semantics to an otherwise familiar INS.
        readonly = command[:2] == '00' and command[2:4] in ('a4', 'b0', 'b1', 'b2', 'b3', 'c0', 'ca', 'cb', 'f2')
        if not readonly and self._pre_snapshot is None:
            if not self.info.iccid:
                raise NotAllowed('A readable ICCID is required to save a pre-write snapshot.')
            base, selections = self._selection_base, list(self._selection_commands)
            self._pre_snapshot = str(snapshots.save(self.read_all()))
            # read_all changes selection. Restore the exact prior selection before
            # sending the operator's APDU, including unknown numeric selections.
            self._select(base)
            with self._sensitive():
                for selection in selections:
                    _, sw = self._io.transmit_unrestricted(selection)
                    if sw.lower() != '9000':
                        raise NotAllowed('Could not restore file selection after the recovery snapshot.')
            self._selection_commands = selections
        # Persist intent before transmitting so an audit failure cannot leave an
        # unrecorded card mutation. A completion entry records the resulting SW.
        audit.unrestricted(self.info.iccid or 'unknown', command, outcome='submitted')
        if command[2:4] == 'a4':
            self._raw_log_unknown = True
        try:
            with self._sensitive(self._raw_log_secret(command)):
                result = self._io.transmit_unrestricted(command)
        except Exception:
            audit.unrestricted(self.info.iccid or 'unknown', command, outcome='transport_failed')
            raise
        finally:
            # Even a failed transport may have changed card security or file state.
            if not readonly:
                self._raw_log_unknown = True
                self._metadata.clear()
                self._adm_verified = False
                self._pins = {ref: PinStatus(ref, None, False, None) for ref in PinRef}
        audit.unrestricted(self.info.iccid or 'unknown', command, outcome='completed', sw=result[1])
        if command[2:4] == 'a4' and result[1].lower() == '9000':
            self._selection_commands.append(command)
        return result

    @serialized
    def apdu_log(self) -> list[ApduLogEntry]:
        """Return independent, already-masked log entries."""
        return [replace(entry) for entry in self._log]

    @serialized
    def subscribe_apdu(self, cb: Callable[[ApduLogEntry], None]) -> Callable[[], None]:
        """Subscribe to masked entries; the returned function removes the subscriber."""
        self._subscribers.append(cb)
        def unsubscribe() -> None:
            with self._lock:
                if cb in self._subscribers:
                    self._subscribers.remove(cb)
        return unsubscribe

    def close(self) -> None:
        """Close idempotently and discard all verification state."""
        with self._lock:
            if self._notifying:
                raise NotAllowed('Card operations cannot run inside an APDU log callback.')
            if not self._closed:
                self._closed = True
                self._adm_verified = False
                self._pins.clear()
                self._subscribers.clear()
                self._io.close()
