"""Private append-only write audit. Free-form descriptions never enter the audit."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from netlabs_sim_studio import paths
from netlabs_sim_studio.api import Change
from .adm import card_id
from .profiles.base import is_secret

_WINDOWS = sys.platform == 'win32'


def append(iccid: str, change: Change, old: str | None, *, outcome: str = 'verified') -> None:
    """Record actual previous/new hex with secret payloads replaced by '**'."""
    now = datetime.now(timezone.utc)
    secret = change.secret or is_secret(change.path)
    entry = {'time': now.isoformat(), 'iccid': card_id(iccid), 'path': change.path,
             'record': change.record, 'old': '**' if secret else old,
             'new': '**' if secret else change.new_raw, 'outcome': outcome, 'secret': secret}
    _write(entry, now)


def unrestricted(iccid: str, command: str, *, outcome: str, sw: str | None = None) -> None:
    """Record an unrestricted command without its payload or response bytes."""
    now = datetime.now(timezone.utc)
    _write({'time': now.isoformat(), 'iccid': card_id(iccid), 'mode': 'unrestricted',
            'command': command[:8].upper() + (' **' if len(command) > 8 else ''),
            'outcome': outcome, 'sw': sw, 'secret': True}, now)


def _write(entry: dict, now: datetime) -> None:
    """Append and fsync one private JSON audit record."""
    fd = os.open(paths.audit_dir() / f'{now:%Y-%m}.jsonl', os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                 **({} if _WINDOWS else {'mode': 0o600}))
    try:
        if not _WINDOWS:
            os.fchmod(fd, 0o600)
        stream = os.fdopen(fd, 'w', encoding='utf-8')
    except BaseException:
        os.close(fd)
        raise
    with stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
