"""TS 33.501 Annex C ECIES SUCI profiles and Open5GS home-network keys."""
from __future__ import annotations
import hashlib
import hmac
import os
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, x25519
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from ._util import octets


def _profile(profile: str) -> str:
    if profile not in ('A','B'):
        raise ValueError('SUCI profile must be A (X25519) or B (secp256r1).')
    return profile


def _private(profile: str, raw: bytes | str):
    _profile(profile)
    data = octets(raw,32,'Home-network private key')
    if profile == 'A':
        return x25519.X25519PrivateKey.from_private_bytes(data)
    try:
        return ec.derive_private_key(int.from_bytes(data,'big'),ec.SECP256R1())
    except ValueError:
        raise ValueError('The secp256r1 private scalar is invalid.') from None


def _public_bytes(profile: str, key) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw) if profile == 'A' else key.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.CompressedPoint)


def _public(profile: str, raw: bytes | str):
    data = octets(raw,32 if profile == 'A' else 33,'SUCI public key')
    try:
        if profile == 'A':
            return x25519.X25519PublicKey.from_public_bytes(data)
        if data[0] not in (2,3):
            raise ValueError
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),data)
    except ValueError:
        raise ValueError('The SUCI public key is invalid.') from None


def generate_hn_keypair(profile: str) -> tuple[str,str]:
    """Generate (private hex, public hex); B public keys use point compression."""
    _profile(profile)
    key = x25519.X25519PrivateKey.generate() if profile == 'A' else ec.generate_private_key(ec.SECP256R1())
    private = (key.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption())
               if profile == 'A' else key.private_numbers().private_value.to_bytes(32,'big'))
    return private.hex(),_public_bytes(profile,key.public_key()).hex()


def public_key(profile: str, private_hex: str) -> str:
    """Derive the public key from a raw home-network private key."""
    return _public_bytes(profile,_private(profile,private_hex).public_key()).hex()


def export_hnet_key(profile: str, private_hex: str) -> str:
    """Return Open5GS hnet-compatible, unencrypted PKCS#8 PEM; do not log it."""
    return _private(profile,private_hex).private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode('ascii')


def write_hnet_key(path: str | Path, profile: str, private_hex: str) -> Path:
    """Create a mode-0600 Open5GS key file exclusively; never overwrite a key."""
    pem = export_hnet_key(profile,private_hex)
    target = Path(path)
    fd = os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='ascii') as stream:
        stream.write(pem)
    return target


def _exchange(profile: str, private, public) -> bytes:
    try:
        return private.exchange(public) if profile == 'A' else private.exchange(ec.ECDH(),public)
    except ValueError:
        raise ValueError('SUCI key agreement failed; check the public key.') from None


def _kdf(shared: bytes, ephemeral_public: bytes) -> tuple[bytes,bytes,bytes]:
    # ANSI X9.63: Z || counter (32-bit big-endian) || SharedInfo1.
    material = b''.join(hashlib.sha256(shared+i.to_bytes(4,'big')+ephemeral_public).digest() for i in (1,2))
    return material[:16],material[16:32],material[32:64]


def conceal(profile: str, hn_public: bytes | str, plaintext: bytes, *,
            ephemeral_private: bytes | str | None = None) -> bytes:
    """Return ephemeral-public || AES-CTR ciphertext || eight-byte HMAC tag.

    Supply ephemeral_private only for deterministic specification self-tests.
    Normal calls always generate a fresh ephemeral key.
    """
    _profile(profile)
    public = _public(profile,hn_public)
    if ephemeral_private is None:
        ephemeral = x25519.X25519PrivateKey.generate() if profile == 'A' else ec.generate_private_key(ec.SECP256R1())
    else:
        ephemeral = _private(profile,ephemeral_private)
    encoded = _public_bytes(profile,ephemeral.public_key())
    key,iv,mac_key = _kdf(_exchange(profile,ephemeral,public),encoded)
    encryptor = Cipher(algorithms.AES(key),modes.CTR(iv)).encryptor()
    ciphertext = encryptor.update(bytes(plaintext))+encryptor.finalize()
    return encoded+ciphertext+hmac.digest(mac_key,ciphertext,'sha256')[:8]


def deconceal(profile: str, hn_private: bytes | str, scheme_output: bytes | str) -> bytes:
    """Authenticate a scheme output before releasing its decrypted plaintext."""
    _profile(profile)
    raw = bytes.fromhex(scheme_output) if isinstance(scheme_output,str) else bytes(scheme_output)
    size = 32 if profile == 'A' else 33
    if len(raw) < size+8:
        raise ValueError('SUCI scheme output is too short.')
    encoded,ciphertext,tag = raw[:size],raw[size:-8],raw[-8:]
    shared = _exchange(profile,_private(profile,hn_private),_public(profile,encoded))
    key,iv,mac_key = _kdf(shared,encoded)
    if not hmac.compare_digest(hmac.digest(mac_key,ciphertext,'sha256')[:8],tag):
        raise ValueError('SUCI MAC verification failed; subscriber identity was not released.')
    decryptor = Cipher(algorithms.AES(key),modes.CTR(iv)).decryptor()
    return decryptor.update(ciphertext)+decryptor.finalize()


def deconceal_suci(suci: str, hn_private: bytes | str) -> str:
    """Resolve an IMSI-based textual suci-0-MCC-MNC-RI-scheme-keyid-output to SUPI."""
    from netlabs_sim_studio.codecs import encode_plmn
    fields = suci.split('-')
    if len(fields) != 8 or fields[:2] != ['suci','0']:
        raise ValueError('Expected an IMSI-based SUCI in suci-0-MCC-MNC-RI-scheme-keyid-output form.')
    _,_,mcc,mnc,routing,scheme,key_id,output = fields
    encode_plmn(mcc,mnc)
    if not routing.isascii() or not routing.isdigit() or not 1 <= len(routing) <= 4 or not key_id.isdigit() or not 0 <= int(key_id) <= 255:
        raise ValueError('SUCI routing indicator or key identifier is invalid.')
    if scheme not in ('1','2'):
        raise ValueError('SUCI de-concealment supports protection schemes 1 (A) and 2 (B).')
    raw = deconceal('A' if scheme == '1' else 'B',hn_private,output)
    # IMSI-based MSIN is low-nibble-first BCD; only the final high nibble may be F.
    digits = ''.join(f'{b&15:x}{b>>4:x}' for b in raw)
    digits = digits[:-1] if digits.endswith('f') else digits
    if not digits.isascii() or not digits.isdigit() or not 1 <= len(digits) <= 15-len(mcc+mnc):
        raise ValueError('The decrypted SUCI does not contain a valid IMSI MSIN.')
    return mcc+mnc+digits
