"""TS 34.108 §8.1.2 XOR test algorithm. Never use for production subscribers.

Like Milenage, the f-functions accept an ignored OPc argument for AKA dispatch.
The 2G sysmo XOR variant is K XOR RAND split into SRES (first four octets)
and Kc (following eight octets); it is distinct from c2/c3 UMTS conversion.
"""
from __future__ import annotations
from ._util import octets, xor


def f2345(k: bytes | str, opc: bytes | str | None, rand: bytes | str) -> tuple[bytes,bytes,bytes,bytes]:
    """Return full 16-byte RES, one/two-octet rotated CK/IK, and bytes 3–8 AK."""
    out = xor(octets(k,16,'K'),octets(rand,16,'RAND'))
    return out,out[1:]+out[:1],out[2:]+out[:2],out[3:9]


def f1(k: bytes | str, opc: bytes | str | None, rand: bytes | str,
       sqn: bytes | str, amf: bytes | str) -> bytes:
    """Compute MAC = first eight octets of XDOUT XOR (SQN || AMF)."""
    out = f2345(k,opc,rand)[0]
    return xor(out[:8],octets(sqn,6,'SQN')+octets(amf,2,'AMF'))


def f1star(k: bytes | str, opc: bytes | str | None, rand: bytes | str,
           sqn: bytes | str, amf: bytes | str = b'\0\0') -> bytes:
    """XOR test resynchronisation uses the same MAC function as authentication."""
    return f1(k,opc,rand,sqn,amf)


def f5star(k: bytes | str, opc: bytes | str | None, rand: bytes | str) -> bytes:
    """XOR test resynchronisation uses the same anonymity key."""
    return f2345(k,opc,rand)[3]


def xor2g(k: bytes | str, rand: bytes | str) -> tuple[bytes,bytes]:
    """Compute the sysmo 2G XOR SRES/Kc pair, without UMTS c2/c3 folding."""
    out = xor(octets(k,16,'K'),octets(rand,16,'RAND'))
    return out[:4],out[4:12]
