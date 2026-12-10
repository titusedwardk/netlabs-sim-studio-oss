"""TS 35.206 Milenage with configurable bit rotations and constants.

The public primitives take K, OPc, RAND in that order and return bytes.
f2345 returns (RES, CK, IK, AK). R/C keyword names are lower-case r1…r5,
c1…c5; rotations are measured in bits. Constants may be 16-byte hex/bytes.
"""
from __future__ import annotations
from Cryptodome.Cipher import AES
from ._util import octets, xor

DEFAULT_R = (64,0,32,64,96)
DEFAULT_C = tuple(i.to_bytes(16,'big') for i in (0,1,2,4,8))


def _constants(params: dict) -> tuple[tuple[int,...],tuple[bytes,...]]:
    params = {key.lower():value for key,value in params.items()}
    unknown = params.keys() - {f'{p}{i}' for p in ('r','c') for i in range(1,6)}
    if unknown:
        raise ValueError('Unknown Milenage constant name.')
    rotations = tuple(params.get(f'r{i+1}',r) for i,r in enumerate(DEFAULT_R))
    if any(not isinstance(r,int) or not 0 <= r <= 127 for r in rotations):
        raise ValueError('Milenage rotations must be integers in the range 0–127 bits.')
    constants = tuple(octets(params.get(f'c{i+1}',c),16,f'C{i+1}') for i,c in enumerate(DEFAULT_C))
    return rotations,constants


def _rot(data: bytes, count: int) -> bytes:
    value = int.from_bytes(data,'big')
    return (((value << count) | (value >> (128-count))) & ((1<<128)-1)).to_bytes(16,'big')


def derive_opc(k: bytes | str, op: bytes | str) -> bytes:
    """Derive OPc = AES-128(K, OP) XOR OP."""
    key,operator = octets(k,16,'K'),octets(op,16,'OP')
    return xor(AES.new(key,AES.MODE_ECB).encrypt(operator),operator)


def _setup(k,opc,rand,params):
    key,operator,challenge = octets(k,16,'K'),octets(opc,16,'OPc'),octets(rand,16,'RAND')
    cipher = AES.new(key,AES.MODE_ECB)
    return cipher,operator,cipher.encrypt(xor(challenge,operator)),*_constants(params)


def _mac(k,opc,rand,sqn,amf,params):
    cipher,operator,temp,r,c = _setup(k,opc,rand,params)
    seq,field = octets(sqn,6,'SQN'),octets(amf,2,'AMF')
    block = _rot(xor((seq+field)*2,operator),r[0])
    return xor(cipher.encrypt(xor(xor(block,temp),c[0])),operator)


def f1(k: bytes | str, opc: bytes | str, rand: bytes | str, sqn: bytes | str,
       amf: bytes | str, **constants) -> bytes:
    """Compute the eight-byte network authentication code MAC-A."""
    return _mac(k,opc,rand,sqn,amf,constants)[:8]


def f1star(k: bytes | str, opc: bytes | str, rand: bytes | str, sqn: bytes | str,
           amf: bytes | str = b'\0\0', **constants) -> bytes:
    """Compute the eight-byte resynchronisation code MAC-S."""
    return _mac(k,opc,rand,sqn,amf,constants)[8:]


def f2345(k: bytes | str, opc: bytes | str, rand: bytes | str, **constants) -> tuple[bytes,bytes,bytes,bytes]:
    """Compute RES, CK, IK and the sequence-number anonymity key AK."""
    cipher,operator,temp,r,c = _setup(k,opc,rand,constants)
    blocks = [xor(cipher.encrypt(xor(_rot(xor(temp,operator),r[i]),c[i])),operator) for i in (1,2,3)]
    return blocks[0][8:],blocks[1],blocks[2],blocks[0][:6]


def f5star(k: bytes | str, opc: bytes | str, rand: bytes | str, **constants) -> bytes:
    """Compute the six-byte resynchronisation anonymity key AK*."""
    cipher,operator,temp,r,c = _setup(k,opc,rand,constants)
    return xor(cipher.encrypt(xor(_rot(xor(temp,operator),r[4]),c[4])),operator)[:6]
