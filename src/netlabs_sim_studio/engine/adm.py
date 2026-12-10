"""ADM encoding and non-secret per-card format preferences."""
from __future__ import annotations

import json
import re
from netlabs_sim_studio import paths
from netlabs_sim_studio.api import AdmFormat


def encode(adm: str, fmt: AdmFormat) -> bytes:
    """Encode exactly eight ADM bytes without case conversion except ASCII_UPPER."""
    fmt = AdmFormat(fmt)
    if fmt == AdmFormat.HEX:
        if not re.fullmatch(r'[0-9a-fA-F]{16}', adm):
            raise ValueError('Hex ADM must contain exactly 16 hexadecimal digits.')
        return bytes.fromhex(adm)
    # Check the original string too: Unicode uppercasing can turn non-ASCII into ASCII.
    try:
        adm.encode('ascii')
        value = (adm.upper() if fmt == AdmFormat.ASCII_UPPER else adm).encode('ascii')
    except UnicodeEncodeError:
        raise ValueError('ADM must contain ASCII characters only.') from None
    if not 1 <= len(value) <= 8:
        raise ValueError('ASCII ADM must contain between 1 and 8 bytes.')
    return value.ljust(8, b'\xff')


def preview(adm: str, fmt: AdmFormat) -> str:
    """Validate input and return a preview containing no ADM bytes."""
    encode(adm, fmt)
    return '00 20 00 0A 08 ' + ' '.join(['**'] * 8)


def remaining(sw: str) -> int | None:
    """An empty VERIFY reports retries only through 63Cx; never guess otherwise."""
    return int(sw[-1], 16) if re.fullmatch(r'63c[0-9a-f]', sw.lower()) else None


def card_id(iccid: str) -> str:
    """Validate an ICCID before using it as a file-system component."""
    if not re.fullmatch(r'[0-9]{1,22}', iccid):
        raise ValueError('A numeric ICCID is required for card storage.')
    return iccid


def known_format(iccid: str | None) -> AdmFormat | None:
    """Load only the format, never an ADM value."""
    if not iccid:
        return None
    try:
        data = json.loads((paths.cards_dir() / f'{card_id(iccid)}.json').read_text())
        return AdmFormat(data['adm_format'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember(iccid: str | None, fmt: AdmFormat) -> None:
    """Atomically persist a successful format as a private, non-secret fact."""
    if not iccid:
        return
    from .storage import atomic_json
    atomic_json(paths.cards_dir() / f'{card_id(iccid)}.json', {'adm_format': fmt.value})
