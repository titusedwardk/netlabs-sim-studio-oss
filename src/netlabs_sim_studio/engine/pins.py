"""PIN APDU encoding. All PIN operations are masked by BaseSession."""
from __future__ import annotations

import re
from netlabs_sim_studio.api import PinRef

REFERENCES = {PinRef.PIN1: '01', PinRef.PIN2: '81', PinRef.UPIN: '11'}


def encode(pin: str, *, puk: bool = False) -> str:
    """Validate decimal PIN/PUK input and pad its ASCII representation to 8 bytes."""
    pattern = r'[0-9]{8}' if puk else r'[0-9]{4,8}'
    if not re.fullmatch(pattern, pin):
        raise ValueError('PUK must contain 8 digits.' if puk else 'PIN must contain 4 to 8 digits.')
    return pin.encode('ascii').ljust(8, b'\xff').hex()


def command(ins: str, ref: PinRef, payload: str = '') -> str:
    """Construct a VERIFY/CHANGE/ENABLE/DISABLE/UNBLOCK command."""
    header = f'00{ins}00{REFERENCES[PinRef(ref)]}'
    return header + (f'{len(payload) // 2:02x}{payload}' if payload else '')
