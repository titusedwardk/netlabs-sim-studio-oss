"""Validation shared by hardware-free cryptographic primitives."""
from __future__ import annotations


def octets(value: bytes | str, length: int | tuple[int, ...], name: str) -> bytes:
    """Validate bytes/hex without putting sensitive input in error messages."""
    try:
        if isinstance(value,str):
            if len(value) % 2 or any(c not in '0123456789abcdefABCDEF' for c in value):
                raise ValueError
            data = bytes.fromhex(value)
        elif isinstance(value,(bytes,bytearray,memoryview)):
            data = bytes(value)
        else:
            raise ValueError
    except (ValueError,TypeError):
        raise ValueError(f'{name} must be bytes or contiguous hexadecimal digits.') from None
    lengths = (length,) if isinstance(length,int) else length
    if len(data) not in lengths:
        raise ValueError(f'{name} must contain {" or ".join(map(str,lengths))} bytes.')
    return data


def xor(a: bytes,b: bytes) -> bytes:
    """XOR equal-sized octet strings, refusing accidental truncation."""
    if len(a) != len(b):
        raise ValueError('XOR operands must have the same length.')
    return bytes(x ^ y for x,y in zip(a,b, strict=False))
