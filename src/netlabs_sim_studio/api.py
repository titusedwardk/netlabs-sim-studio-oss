"""Shared contract between the four packages of netLabs!UG SIM Studio.

    engine/   card I/O (pySim as a library), ADM safety, snapshots, audit, card profiles
    codecs/ crypto/ plans/   pure encoders/decoders, AKA algorithms, ChangeSet planners
    gui/      PySide6 desktop app
    vault/ corenet/ batch/ cli/ packaging/   secrets vault, core push over SSH, batch, CLI, builds

This module is the shared contract between the packages.
Everything here is plain Python (no Qt) so every package can import it.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable

APP_NAME = "netLabs!UG SIM Studio"
APP_ID = "netlabs-sim-studio"


# --------------------------------------------------------------------------- errors
class StudioError(Exception):
    """Base class. str(e) must be a sentence a user can read."""


class CardRemoved(StudioError): ...
class NotAllowed(StudioError): ...            # capability missing / access rule forbids it
class ConfirmationRequired(StudioError): ...  # destructive call made without confirmed=True
class AdmConfirmationRequired(ConfirmationRequired): ...  # retries unknown or <= 3
class AdmBlocked(StudioError): ...


class AdmFailed(StudioError):
    def __init__(self, msg: str, remaining: int | None):
        super().__init__(msg)
        self.remaining = remaining


class VaultLocked(StudioError): ...


# --------------------------------------------------------------------------- reader / card
@dataclass(frozen=True)
class ReaderInfo:
    index: int
    name: str
    card_present: bool


@dataclass
class CardInfo:
    reader: ReaderInfo
    atr: str                          # hex, upper case
    iccid: str | None
    profile_id: str                   # 'sysmo-sja2' | 'sysmo-sja5' | 'eastcompeace' | 'generic'
    profile_name: str                 # human readable
    applications: list[str]           # e.g. ['ADF.USIM', 'ADF.ISIM']
    has_df_5gs: bool
    profile_overridden: bool = False  # user forced a profile instead of auto-detect


class Capability(str, enum.Enum):
    WRITE_IMSI = "write_imsi"
    WRITE_ICCID = "write_iccid"
    WRITE_MSISDN = "write_msisdn"
    WRITE_SPN = "write_spn"
    WRITE_AD = "write_ad"
    WRITE_ACC = "write_acc"
    WRITE_PLMN_LISTS = "write_plmn_lists"
    WRITE_EHPLMN = "write_ehplmn"
    RESET_LOCI = "reset_loci"
    WRITE_SERVICES = "write_services"
    WRITE_AUTH_KEYS = "write_auth_keys"          # K / OP / OPc
    SELECT_ALGORITHM = "select_algorithm"        # milenage / xor / comp128 / sha1-aka / tuak
    TUAK = "tuak"
    WRITE_MILENAGE_CONSTANTS = "write_milenage_constants"
    WRITE_SQN_CONFIG = "write_sqn_config"
    ISIM = "isim"
    DF_5GS = "df_5gs"
    WRITE_SUCI = "write_suci"
    CREATE_FILES = "create_files"
    AUTHENTICATE = "authenticate"
    PIN_MANAGEMENT = "pin_management"


@dataclass(frozen=True)
class CapabilityState:
    capability: Capability
    available: bool
    reason: str = ""          # shown greyed-out in the GUI, e.g. "ADF.USIM allows no admin CREATE (6982)"
    needs_adm: bool = True


# --------------------------------------------------------------------------- ADM
class AdmFormat(str, enum.Enum):
    HEX = "hex"                   # exactly 16 hex digits -> 8 bytes
    ASCII = "ascii"               # bytes as typed, right-padded with 0xFF to 8
    ASCII_UPPER = "ascii-upper"   # upper-cased first, then as ASCII (Eastcompeace)


@dataclass
class AdmStatus:
    verified: bool
    remaining: int | None              # None = card does not report it (SJA2 answers 6F00)
    blocked: bool = False
    known_good_format: AdmFormat | None = None   # remembered per ICCID; never the ADM itself


# --------------------------------------------------------------------------- PINs
class PinRef(str, enum.Enum):
    PIN1 = "pin1"     # key reference 0x01
    PIN2 = "pin2"     # key reference 0x81
    UPIN = "upin"     # key reference 0x11


@dataclass
class PinStatus:
    ref: PinRef
    enabled: bool | None
    verified: bool
    remaining: int | None
    puk_remaining: int | None = None


# --------------------------------------------------------------------------- files / snapshots
@dataclass
class FileValue:
    path: str                         # pySim-style path, e.g. 'MF/ADF.USIM/EF.IMSI'
    structure: str = "unknown"        # 'transparent' | 'linear_fixed' | 'cyclic' | 'df' | 'unknown'
    raw: str | None = None            # transparent EF content, hex lower case
    records: list[str] | None = None  # record EFs: hex per record, records[n-1] == record n
    decoded: Any = None               # JSON-serialisable decode
    sw: str | None = None
    error: str | None = None          # e.g. 'not present (6A82)'
    access: dict[str, str] | None = None   # ARR summary, e.g. {'read': 'ALW', 'update': 'ADM1'}
    secret: bool = False              # key material; never written to snapshots/logs unmasked
    size: int | None = None           # SELECT-reported EF length in bytes, including redacted EFs


@dataclass
class Snapshot:
    iccid: str
    profile_id: str
    atr: str
    taken_at: str                     # ISO-8601 UTC
    app_version: str
    files: dict[str, FileValue] = field(default_factory=dict)
    note: str = ""

    def get(self, path: str) -> FileValue | None:
        return self.files.get(path)


# --------------------------------------------------------------------------- changes
@dataclass
class Change:
    path: str
    new_raw: str                      # full new content (transparent) or full record, hex
    old_raw: str | None = None        # from the snapshot; None when unknown
    record: int | None = None         # 1-based record number; None = transparent update
    description: str = ""             # 'IMSI 999700000000001 -> 001010000000001'
    old_text: str = ""                # decoded, human; masked by the producer when secret
    new_text: str = ""
    secret: bool = False
    requires: Capability | None = None

    def __repr__(self) -> str:
        def show(v: str | None) -> str | None:
            return None if v is None else (f"<secret {len(v) // 2}B>" if self.secret else v)
        return (f"Change(path={self.path!r}, record={self.record!r}, old_raw={show(self.old_raw)!r}, "
                f"new_raw={show(self.new_raw)!r}, description={self.description!r}, secret={self.secret})")


@dataclass
class ChangeSet:
    title: str
    changes: list[Change] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.changes)

    def extend(self, other: "ChangeSet") -> "ChangeSet":
        self.changes.extend(other.changes)
        self.warnings.extend(other.warnings)
        return self


@dataclass
class ApplyResult:
    ok: bool
    applied: list[Change] = field(default_factory=list)
    failed: Change | None = None
    error: str | None = None
    pre_snapshot_path: str | None = None
    verified: bool = False            # every applied change was read back and matched


@dataclass
class ApduLogEntry:
    ts: float
    command: str          # hex; secret data replaced by '**'
    response: str         # hex data (without SW); masked when secret
    sw: str
    sw_text: str
    masked: bool = False
    note: str = ""


# --------------------------------------------------------------------------- auth
@dataclass
class AuthResponse:
    sw: str
    kind: str                       # 'success' | 'sync_failure' | 'mac_failure' | 'error'
    res: str | None = None
    ck: str | None = None
    ik: str | None = None
    kc: str | None = None
    auts: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class PlmnEntry:
    mcc: str
    mnc: str                        # 2 or 3 digits, string
    act: frozenset[str] = frozenset({"utran", "eutran", "ngran", "gsm"})


# --------------------------------------------------------------------------- vault
@dataclass
class CardSecrets:
    iccid: str
    imsi: str | None = None
    ki: str | None = None
    opc: str | None = None
    op: str | None = None
    algorithm: str | None = None    # 'milenage' | 'xor' | 'tuak' | 'comp128v1' ...
    adm1: str | None = None
    adm_format: AdmFormat | None = None
    pin1: str | None = None
    puk1: str | None = None
    pin2: str | None = None
    puk2: str | None = None
    extra: dict[str, str] = field(default_factory=dict)   # e.g. KIc/KID/KIK
    note: str = ""


@runtime_checkable
class Vault(Protocol):
    @property
    def enabled(self) -> bool: ...
    @property
    def unlocked(self) -> bool: ...
    def set_enabled(self, on: bool, passphrase: str | None = None, *, wipe: bool = False) -> None: ...
    def unlock(self, passphrase: str) -> None: ...
    def lock(self) -> None: ...
    def get(self, iccid: str) -> CardSecrets | None: ...      # None when disabled or absent
    def put(self, secrets: CardSecrets) -> None: ...         # no-op when disabled; VaultLocked when locked
    def delete(self, iccid: str) -> None: ...
    def list(self) -> list[str]: ...


# --------------------------------------------------------------------------- engine
@runtime_checkable
class CardSession(Protocol):
    info: CardInfo

    def capabilities(self) -> list[CapabilityState]: ...
    def read_all(self, progress: Callable[[int, int, str], None] | None = None) -> Snapshot: ...
    def read_file(self, path: str) -> FileValue: ...
    def list_tree(self) -> list[str]: ...

    def adm_status(self) -> AdmStatus: ...
    def adm_apdu_preview(self, adm: str, fmt: AdmFormat) -> str: ...   # masked APDU text
    def verify_adm(self, adm: str, fmt: AdmFormat, *, confirmed: bool = False) -> AdmStatus: ...

    def pin_status(self, ref: PinRef) -> PinStatus: ...
    def verify_pin(self, ref: PinRef, pin: str) -> PinStatus: ...
    def change_pin(self, ref: PinRef, old: str, new: str) -> PinStatus: ...
    def set_pin_enabled(self, ref: PinRef, pin: str, enabled: bool) -> PinStatus: ...
    def unblock_pin(self, ref: PinRef, puk: str, new_pin: str) -> PinStatus: ...

    def apply(self, changes: ChangeSet, *, confirmed: bool = False) -> ApplyResult: ...
    def restore_plan(self, snapshot: Snapshot) -> ChangeSet: ...

    def authenticate(self, rand: bytes, autn: bytes, app: str = "USIM") -> AuthResponse: ...

    def send_apdu(self, apdu_hex: str) -> tuple[str, str]: ...        # (data_hex, sw)
    def send_apdu_unrestricted(self, apdu_hex: str, *, confirmed: bool) -> tuple[str, str]: ...
    def apdu_log(self) -> list[ApduLogEntry]: ...
    def subscribe_apdu(self, cb: Callable[[ApduLogEntry], None]) -> Callable[[], None]: ...
    def close(self) -> None: ...


@runtime_checkable
class CardService(Protocol):
    def list_readers(self) -> list[ReaderInfo]: ...
    def available_profiles(self) -> list[tuple[str, str]]: ...          # (profile_id, name)
    def connect(self, reader_index: int, profile_override: str | None = None) -> CardSession: ...
    def watch(self, callback: Callable[[list[ReaderInfo]], None]) -> Callable[[], None]: ...


# --------------------------------------------------------------------------- GUI hosting
@runtime_checkable
class AppContext(Protocol):
    """What a GUI tab page gets. Implemented by gui/; used by every tab, including ops tabs."""

    def session(self) -> CardSession | None: ...
    def snapshot(self) -> Snapshot | None: ...          # latest read_all of the current card
    def vault(self) -> Vault: ...
    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
            on_error: Callable[[BaseException], None] | None = None, busy_text: str = "") -> None: ...
    def queue(self, changes: ChangeSet) -> None: ...     # pending changes; user reviews + applies globally
    def request_adm(self) -> None: ...
    def subscribe(self, event: str, cb: Callable[..., None]) -> Callable[[], None]: ...
    # events: 'card' (CardInfo | None), 'snapshot' (Snapshot), 'applied' (ApplyResult), 'vault' (Vault)
    def notify(self, text: str, level: str = "info") -> None: ...    # 'info' | 'warn' | 'error'
    def settings(self) -> dict[str, Any]: ...            # persistent, non-secret
    def save_settings(self) -> None: ...
