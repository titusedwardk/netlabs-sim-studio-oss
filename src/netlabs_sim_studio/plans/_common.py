"""Shared snapshot-only change construction; never performs card I/O."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from netlabs_sim_studio.api import Capability, Change, ChangeSet, FileValue, NotAllowed, Snapshot
from netlabs_sim_studio.codecs import hex_bytes

USIM = 'MF/ADF.USIM/'
ISIM = 'MF/ADF.ISIM/'
FIVEG = USIM + 'DF.5GS/'
SYSTEM = 'MF/DF.SYSTEM/'


def present(snap: Snapshot, path: str) -> FileValue | None:
    """Return readable file metadata, excluding missing/failed selections."""
    value = snap.get(path)
    return value if value and not value.error and value.sw in (None, '9000') else None


def need(snap: Snapshot, path: str, *, allow_unknown: bool = False) -> FileValue:
    """Require an existing readable EF rather than planning a file creation."""
    value = present(snap, path)
    if value is None or (not allow_unknown and value.raw is None and value.records is None):
        raise NotAllowed(f'{path} is absent or unreadable; read the file before planning changes.')
    return value


def add(plan: ChangeSet, snap: Snapshot, path: str, raw: str, capability: Capability,
        description: str, *, record: int | None = None, secret: bool = False,
        text: str | None = None, decode: Callable[[str], Any] | None = None) -> None:
    """Append a complete change with masked text and skip byte-identical edits."""
    value = need(snap, path, allow_unknown=secret)
    old = value.raw
    if record is not None:
        if not value.records or not 1 <= record <= len(value.records):
            raise NotAllowed(f'{path} record {record} is absent; records cannot be created by a planner.')
        old = value.records[record - 1]
    raw = hex_bytes(raw).hex()
    if old is not None and len(raw) != len(old):
        raise ValueError(f'{path} requires {len(old)//2} bytes; the proposed value has {len(raw)//2}.')
    if old is not None and old.lower() == raw:
        return
    if secret:
        old_text, new_text = '<secret>', '<secret>'
    else:
        old_text = str(value.decoded) if value.decoded is not None else (old or 'unknown')
        if decode is not None and old is not None:
            try:
                old_text = str(decode(old))
            except (ValueError, KeyError, TypeError):
                old_text = 'Invalid or uninitialised value'
        old_text = old_text or 'Empty'
        new_text = (text if text is not None else raw) or 'Empty'
    plan.changes.append(Change(path, raw, old, record, description, old_text, new_text, secret, capability))


def location_warnings(snap: Snapshot, plan: ChangeSet) -> None:
    """Flag known location rejection states left outside this plan."""
    changed = {c.path for c in plan.changes}
    for path, value in snap.files.items():
        if path.endswith(('EF.LOCI', 'EF.PSLOCI', 'EF.EPSLOCI', 'EF.5GS3GPPLOCI')) and value.raw and path not in changed:
            if int(value.raw[-2:], 16) & 7 in (2, 3):
                plan.warnings.append(f'{path} still contains a location reject state; reset location information.')
