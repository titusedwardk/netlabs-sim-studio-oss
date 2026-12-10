"""AKA vector generation, response comparison and authenticated resynchronisation."""
from __future__ import annotations
from dataclasses import dataclass, field
from hmac import compare_digest
import secrets
from typing import Any
from netlabs_sim_studio.api import AuthResponse
from . import milenage, xor3g, tuak
from ._util import octets, xor


@dataclass(frozen=True, repr=False)
class AuthVector:
    """Secret-bearing vector with byte-valued fields and a masked representation."""
    rand: bytes
    autn: bytes
    xres: bytes
    ck: bytes
    ik: bytes
    ak: bytes

    def __repr__(self) -> str:
        return 'AuthVector(<secret>)'


@dataclass(frozen=True)
class AkaCheck:
    """Human-readable outcome without disclosing response/key values."""
    ok: bool
    kind: str
    details: list[str] = field(default_factory=list)


def _algorithm(name: str):
    algorithms = {'milenage':milenage,'xor':xor3g,'xor3g':xor3g,'tuak':tuak}
    if name not in algorithms:
        raise ValueError('AKA algorithm must be milenage, xor or tuak.')
    return algorithms[name]


def generate_vector(k: bytes | str, opc: bytes | str | None = None, sqn: int = 0,
                    amf: str = '8000', rand: bytes | None = None,
                    algorithm: str = 'milenage', **algo_params: Any) -> AuthVector:
    """Build a vector; use opc= for OPc/TOPc or op= for OP/TOP, exclusively.

    Output lengths use bits. Milenage RES can be 32/64 bits; XOR RES can
    be 32/128 bits. TUAK lengths/iterations use the primitive keywords.
    AKA AUTN has an eight-byte MAC, so TUAK MAC length is fixed to 64 here.
    """
    module = _algorithm(algorithm)
    if not isinstance(sqn,int) or isinstance(sqn,bool) or not 0 <= sqn < 1<<48:
        raise ValueError('SQN must be an unsigned 48-bit integer.')
    op = algo_params.pop('op',None)
    if opc is not None and op is not None:
        raise ValueError('Specify OP or OPc, never both.')
    if module is not xor3g:
        if opc is None:
            if op is None:
                raise ValueError('An operator key (OP/OPc, or TOP/TOPc for TUAK) is required.')
            opc = (tuak.derive_topc(k,op,iterations=algo_params.get('iterations',1)) if module is tuak else milenage.derive_opc(k,op))
    elif op is not None or opc is not None:
        raise ValueError('XOR does not use an operator key.')
    challenge = secrets.token_bytes(16) if rand is None else octets(rand,16,'RAND')
    seq,field = sqn.to_bytes(6,'big'),octets(amf,2,'AMF')
    response_bits = None if module is tuak else algo_params.pop('res_len',None)
    if response_bits is not None and response_bits not in ((32,64) if module is milenage else (32,128)):
        raise ValueError('RES length is unsupported; authentication-vector lengths are in bits.')
    if module is tuak:
        mac_length = algo_params.pop('mac_len',64)
        if mac_length != 64:
            raise ValueError('AKA AUTN requires a 64-bit MAC; use TUAK primitives for other MAC lengths.')
        mac_params = {'iterations':algo_params.get('iterations',1)}
    else:
        mac_params = algo_params
    res,ck,ik,ak = module.f2345(k,opc,challenge,**algo_params)
    mac = module.f1(k,opc,challenge,seq,field,**mac_params)
    if response_bits is not None:
        res = res[:response_bits//8]
    return AuthVector(challenge,xor(seq,ak)+field+mac,res,ck,ik,ak)


def check(vector: AuthVector, response: AuthResponse) -> AkaCheck:
    """Compare RES/CK/IK in constant-time; report field names, never values."""
    if response.kind != 'success' or response.sw.lower() != '9000':
        return AkaCheck(False,response.kind if response.kind != 'success' else 'error',
                        ['Card authentication did not succeed.'])
    details = []
    for label,expected,actual in [('RES',vector.xres,response.res),('CK',vector.ck,response.ck),('IK',vector.ik,response.ik)]:
        try:
            matches = actual is not None and compare_digest(expected,octets(actual,len(expected),label))
        except ValueError:
            matches = False
        if not matches:
            details.append(f'{label} is missing or does not match.')
    return AkaCheck(not details,'success' if not details else 'mismatch',details)


def resync_sqn(k: bytes | str, opc: bytes | str | None, rand: bytes | str,
               auts: bytes | str, algorithm: str = 'milenage', **algo_params: Any) -> int:
    """Recover SQN_MS from AUTS only after verifying MAC-S with AMF 0000."""
    module = _algorithm(algorithm)
    token,challenge = octets(auts,14,'AUTS'),octets(rand,16,'RAND')
    seq = xor(token[:6],module.f5star(k,opc,challenge,**algo_params))
    mac = module.f1star(k,opc,challenge,seq,b'\0\0',**algo_params)
    if not compare_digest(mac,token[6:]):
        raise ValueError('AUTS MAC-S verification failed; SQN was not accepted.')
    return int.from_bytes(seq,'big')
