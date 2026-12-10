"""TS 35.231 TUAK and its Keccak-f[1600] permutation, in pure Python.

Lengths are in bits. Primitives accept K, TOPc, RAND in that order; f2345
returns RES, CK, IK, AK. Python does not provide constant-time execution;
these functions are intended for local card-programming verification.
"""
from __future__ import annotations
from ._util import octets

_MASK = (1 << 64)-1
_RHO = (0,1,62,28,27,36,44,6,55,20,3,10,43,25,39,41,45,15,21,8,18,2,61,56,14)
_RC = (0x1,0x8082,0x800000000000808a,0x8000000080008000,
       0x808b,0x80000001,0x8000000080008081,0x8000000000008009,
       0x8a,0x88,0x80008009,0x8000000a,0x8000808b,0x800000000000008b,
       0x8000000000008089,0x8000000000008003,0x8000000000008002,
       0x8000000000000080,0x800a,0x800000008000000a,0x8000000080008081,
       0x8000000000008080,0x80000001,0x8000000080008008)


def _rol(a: int, n: int) -> int:
    return ((a << n) | (a >> (64-n))) & _MASK


def keccak_f1600(state: bytes) -> bytes:
    """Apply all 24 rounds to 200 bytes using Keccak's little-endian lanes."""
    raw = octets(state,200,'Keccak state')
    a = [int.from_bytes(raw[i:i+8],'little') for i in range(0,200,8)]
    for rc in _RC:
        columns = [a[x]^a[x+5]^a[x+10]^a[x+15]^a[x+20] for x in range(5)]
        delta = [columns[(x-1)%5]^_rol(columns[(x+1)%5],1) for x in range(5)]
        a = [v ^ delta[i%5] for i,v in enumerate(a)]
        b = [0]*25
        for y in range(5):
            for x in range(5):
                b[y+5*((2*x+3*y)%5)] = _rol(a[x+5*y],_RHO[x+5*y])
        a = [b[x+5*y] ^ ((~b[(x+1)%5+5*y]) & b[(x+2)%5+5*y]) for y in range(5) for x in range(5)]
        a[0] ^= rc
    return b''.join(v.to_bytes(8,'little') for v in a)


def _run(k,operator,instance,rand,sqn,amf,iterations):
    key = octets(k,(16,32),'K')
    op = octets(operator,32,'TOP/TOPc')
    if not isinstance(iterations,int) or not 1 <= iterations <= 255:
        raise ValueError('Keccak iterations must be an integer in the range 1–255.')
    block = (op[::-1] + bytes([instance | (len(key)//32)]) + b'TUAK1.0'[::-1]
             + octets(rand,16,'RAND')[::-1] + octets(amf,2,'AMF')[::-1]
             + octets(sqn,6,'SQN')[::-1] + key[::-1] + b'\0'*(32-len(key))
             + b'\x1f' + b'\0'*38 + b'\x80' + b'\0'*64)
    for _ in range(iterations):
        block = keccak_f1600(block)
    return block


def derive_topc(k: bytes | str, top: bytes | str, *, iterations: int = 1) -> bytes:
    """Derive the 32-byte subscriber-specific TOPc from TOP and K."""
    return _run(k,top,0,b'\0'*16,b'\0'*6,b'\0'*2,iterations)[:32][::-1]


def _mac(k,topc,rand,sqn,amf,mac_len,iterations,star):
    if mac_len not in (64,128,256):
        raise ValueError('TUAK MAC length must be 64, 128 or 256 bits.')
    instance = {64:8,128:16,256:32}[mac_len] | (128 if star else 0)
    return _run(k,topc,instance,rand,sqn,amf,iterations)[:mac_len//8][::-1]


def f1(k: bytes | str, topc: bytes | str, rand: bytes | str, sqn: bytes | str,
       amf: bytes | str, *, mac_len: int = 64, iterations: int = 1) -> bytes:
    """Compute TUAK MAC-A with 64, 128 or 256 bits."""
    return _mac(k,topc,rand,sqn,amf,mac_len,iterations,False)


def f1star(k: bytes | str, topc: bytes | str, rand: bytes | str, sqn: bytes | str,
           amf: bytes | str = b'\0\0', *, mac_len: int = 64, iterations: int = 1) -> bytes:
    """Compute TUAK resynchronisation MAC-S."""
    return _mac(k,topc,rand,sqn,amf,mac_len,iterations,True)


def f2345(k: bytes | str, topc: bytes | str, rand: bytes | str, *, res_len: int = 64,
          ck_len: int = 128, ik_len: int = 128, iterations: int = 1) -> tuple[bytes,bytes,bytes,bytes]:
    """Compute TUAK RES (32–256), CK/IK (128/256) and 48-bit AK."""
    if res_len not in (32,64,128,256) or ck_len not in (128,256) or ik_len not in (128,256):
        raise ValueError('TUAK RES must be 32/64/128/256 bits and CK/IK must be 128/256 bits.')
    instance = 0x40 | {32:0,64:8,128:16,256:32}[res_len] | (4 if ck_len == 256 else 0) | (2 if ik_len == 256 else 0)
    block = _run(k,topc,instance,rand,b'\0'*6,b'\0'*2,iterations)
    return block[:res_len//8][::-1],block[32:32+ck_len//8][::-1],block[64:64+ik_len//8][::-1],block[96:102][::-1]


def f5star(k: bytes | str, topc: bytes | str, rand: bytes | str, *, iterations: int = 1) -> bytes:
    """Compute TUAK resynchronisation AK*."""
    return _run(k,topc,0xc0,rand,b'\0'*6,b'\0'*2,iterations)[96:102][::-1]
