"""Cryptographically random key generation, without persistence or logging."""
from __future__ import annotations
import secrets


def random_key(nbytes: int = 16) -> str:
    """Generate nbytes of operating-system randomness as lower-case hex."""
    if not isinstance(nbytes,int) or isinstance(nbytes,bool) or not 1 <= nbytes <= 4096:
        raise ValueError('Key length must be between 1 and 4096 bytes.')
    return secrets.token_hex(nbytes)
