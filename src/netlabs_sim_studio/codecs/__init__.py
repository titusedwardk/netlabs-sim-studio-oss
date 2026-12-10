"""Pure SIM/USIM/ISIM file codecs, using pySim's file definitions.

Hex strings are lower case. Decoders return strings, ``PlmnEntry`` objects,
or ordinary dictionaries (SPN, MSISDN and SUCI calculation information).
No imports in this package establish a card or reader connection.
"""
from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from typing import Any

from pySim import ts_31_102 as usim, ts_31_103 as isim, ts_51_011 as sim
from pySim.utils import enc_plmn, dec_plmn

from netlabs_sim_studio.api import PlmnEntry


def hex_bytes(raw: str, length: int | None = None) -> bytes:
    """Validate contiguous hexadecimal data, optionally of an exact byte length."""
    if not isinstance(raw, str) or len(raw) % 2 or any(c not in '0123456789abcdefABCDEF' for c in raw):
        raise ValueError('Expected an even number of hexadecimal digits.')
    data = bytes.fromhex(raw)
    if length is not None and len(data) != length:
        raise ValueError(f'Expected {length} bytes of hexadecimal data.')
    return data


def _digits(value: str, lengths: Iterable[int], label: str) -> None:
    if not isinstance(value, str) or len(value) not in lengths or not value.isascii() or not value.isdigit():
        raise ValueError(f'{label} must contain the required number of decimal digits.')


def pad_file(raw: str, length: int | None) -> str:
    """Pad an encoded value with FF, refusing to truncate an oversized value."""
    size = len(hex_bytes(raw))
    if length is not None and (length < size or length < 0):
        raise ValueError(f'Encoded value needs {size} bytes; the file has {length}.')
    return raw.lower() if length is None else raw.lower().ljust(length * 2, 'f')


def encode_imsi(imsi: str) -> str:
    """Encode a 5–15 digit IMSI as the nine-byte EF.IMSI."""
    _digits(imsi, range(5, 16), 'IMSI')
    return sim.EF_IMSI().encode_hex({'imsi': imsi}).lower()


def decode_imsi(raw: str) -> str:
    """Decode EF.IMSI, rejecting malformed length/parity information."""
    data = hex_bytes(raw, 9)
    if data[1] & 15 not in (1,9):
        raise ValueError('EF.IMSI contains an invalid identity type or parity nibble.')
    value = sim.EF_IMSI().decode_hex(raw.lower())['imsi']
    if value is None:
        raise ValueError('EF.IMSI has invalid length or parity information.')
    _digits(value, range(5, 16), 'IMSI')
    return value


def encode_plmn(mcc: str, mnc: str) -> str:
    """Encode a PLMN while preserving a two- versus three-digit MNC."""
    _digits(mcc, [3], 'MCC')
    _digits(mnc, [2, 3], 'MNC')
    return enc_plmn(mcc, mnc).lower()


def decode_plmn(raw: str) -> tuple[str, str] | None:
    """Decode a PLMN; FF FF FF is an unused entry and returns None."""
    hex_bytes(raw, 3)
    if raw.lower() == 'ffffff':
        return None
    value = dec_plmn(raw.lower())
    encode_plmn(value['mcc'], value['mnc'])
    return value['mcc'], value['mnc']


# The basic GSM/COMPACT bits used by the testbed predate the optional EC-GSM
# qualifier bits. pySim's current encoder always adds qualifiers to GSM. Keep
# that legacy representation (C8C0) when the caller requests the basic set.
_ACT = {'utran': 0x8000, 'eutran': 0x4000, 'ngran': 0x0800,
        'gsm': 0x0080, 'gsm-compact': 0x0040, 'cdma2000-hrpd': 0x0020,
        'cdma2000-1xrtt': 0x0010, 'eutran-wb-s1': 0x6000,
        'eutran-nb-s1': 0x5000, 'ec-gsm-iot': 0x0088}


def encode_plmn_act(entry: PlmnEntry) -> str:
    """Encode one five-byte PLMNwAcT entry; access names use lower case."""
    unknown = set(entry.act) - _ACT.keys()
    if unknown:
        raise ValueError('Unknown access technology: ' + ', '.join(sorted(unknown)))
    bits = 0
    for name in entry.act:
        bits |= _ACT[name]
    return encode_plmn(entry.mcc, entry.mnc) + bits.to_bytes(2, 'big').hex()


def decode_plmn_act(raw: str) -> PlmnEntry | None:
    """Decode a PLMNwAcT entry, including GSM COMPACT and E-UTRAN variants."""
    hex_bytes(raw, 5)
    plmn = decode_plmn(raw[:6])
    if plmn is None:
        return None
    bits = int(raw[6:], 16)
    acts = {name for name in ('utran', 'ngran', 'gsm-compact', 'cdma2000-hrpd', 'cdma2000-1xrtt') if bits & _ACT[name]}
    e = bits & 0x7000
    if e in (0x4000, 0x7000):
        acts.add('eutran')
    elif e == 0x6000:
        acts.add('eutran-wb-s1')
    elif e == 0x5000:
        acts.add('eutran-nb-s1')
    if bits & 0x0080:
        if bits & 0x000C in (0, 4, 12):
            acts.add('gsm')
        if bits & 0x000C in (8, 12):
            acts.add('ec-gsm-iot')
    return PlmnEntry(*plmn, frozenset(acts))


def encode_spn(name: str, display_cond: int = 0, length: int = 17) -> str:
    """Encode SPN using pySim's unpacked GSM alphabet/UCS2 selection."""
    if not 0 <= display_cond <= 3:
        raise ValueError('SPN display condition must be 0–3; reserved bits must be zero.')
    if length < 2:
        raise ValueError('EF.SPN must have room for a display byte and a name.')
    # EF_SPN's own construct is fixed to the standard 16 character octets.
    from osmocom.construct import GsmOrUcs2String
    try:
        if length == 17:
            return sim.EF_SPN().encode_hex({'rfu':0, 'hide_in_oplmn':bool(display_cond & 2),
                'show_in_hplmn':bool(display_cond & 1), 'spn':name}).lower()
        encoded = GsmOrUcs2String(length - 1).build(name)
    except Exception:
        raise ValueError('SPN does not fit the file in GSM alphabet or UCS2 encoding.') from None
    return bytes([display_cond]).hex() + encoded.hex()


def decode_spn(raw: str) -> dict[str, Any]:
    """Return SPN, display_cond and pySim's display-condition booleans."""
    data = hex_bytes(raw)
    if len(data) < 2:
        raise ValueError('EF.SPN is too short.')
    from osmocom.construct import GsmOrUcs2String
    name = (sim.EF_SPN().decode_hex(raw)['spn'] if len(data) == 17 else
            GsmOrUcs2String(len(data) - 1).parse(data[1:]))
    return {'spn': name, 'display_cond': data[0], 'rfu': data[0] >> 2,
            'show_in_hplmn': bool(data[0] & 1), 'hide_in_oplmn': bool(data[0] & 2)}


def encode_ad(mnc_length: int, raw: str = '00000002') -> str:
    """Change only EF.AD's MNC-length nibble, preserving all other bytes."""
    if mnc_length not in (2, 3):
        raise ValueError('MNC length must be 2 or 3.')
    data = bytearray(hex_bytes(raw))
    if len(data) < 4:
        raise ValueError('EF.AD does not contain the MNC-length byte.')
    data[3] = (data[3] & 0xf0) | mnc_length
    return data.hex()


def decode_ad(raw: str) -> int | None:
    """Return the configured MNC length, or None for an absent/unknown nibble."""
    data = hex_bytes(raw)
    if len(data) < 3:
        raise ValueError('EF.AD must contain at least three bytes.')
    return data[3] & 15 if len(data) >= 4 and data[3] & 15 in (2, 3) else None


def encode_acc(acc: int | Iterable[int]) -> str:
    """Encode a 16-bit access-class mask, or an iterable of classes 0–15."""
    if isinstance(acc, int):
        if not 0 <= acc <= 65535:
            raise ValueError('ACC mask must fit in 16 bits.')
        classes = [i for i in range(16) if acc & (1 << i)]
    else:
        classes = list(acc)
        if any(not isinstance(i, int) or not 0 <= i <= 15 for i in classes):
            raise ValueError('Access classes must be in the range 0–15.')
    return sim.EF_ACC().encode_hex(sim.EF_ACC.acc_list(*classes)).lower()


def decode_acc(raw: str) -> set[int]:
    """Decode the enabled access classes."""
    hex_bytes(raw, 2)
    return {i for i in range(16) if int(raw, 16) & (1 << i)}


def encode_msisdn(number: str, alpha_id: str = '', ton: str | int | None = None,
                  npi: str | int = 'isdn_e164', length: int = 34) -> str:
    """Encode one EF.MSISDN record, including alpha ID and TON/NPI."""
    international = number.startswith('+')
    number = number.removeprefix('+')
    _digits(number, range(1, 21), 'MSISDN')
    if length < 14:
        raise ValueError('An MSISDN record must contain at least 14 bytes.')
    ton = ton if ton is not None else ('international' if international else 'unknown')
    return sim.EF_MSISDN().encode_record_hex({
        'alpha_id': alpha_id, 'len_of_bcd': 1 + (len(number) + 1) // 2,
        'ton_npi': {'ext': True, 'type_of_number': ton, 'numbering_plan_id': npi},
        'dialing_nr': number}, 1, total_len=length).lower()


def decode_msisdn(raw: str) -> dict[str, Any]:
    """Decode one MSISDN record; unused FF records return an empty number."""
    data = hex_bytes(raw)
    if len(data) < 14:
        raise ValueError('An MSISDN record must contain at least 14 bytes.')
    if data == b'\xff' * len(data):
        return {'number': '', 'alpha_id': '', 'dialing_nr': ''}
    value = sim.EF_MSISDN().decode_record_hex(raw.lower(), 1)
    value['number'] = ('+' if value['ton_npi']['type_of_number'] == 'international' else '') + value['dialing_nr']
    return value


def encode_loci_reset(kind: str, mcc: str, mnc: str, length: int) -> str:
    """Reset temporary identities and location status to 'not updated'."""
    plmn = bytes.fromhex(encode_plmn(mcc, mnc))
    if kind == 'loci':
        ef, value, size = usim.EF_LOCI(), {'tmsi': b'\xff'*4, 'lai': {'mcc_mnc': f'{mcc}-{mnc}', 'lac': b'\xff\xfe'}, 'rfu': 255, 'lu_status': 1}, 11
    elif kind == 'psloci':
        ef, value, size = usim.EF_PSLOCI(), {'ptmsi': b'\xff'*4, 'ptmsi_sig': b'\xff'*3, 'rai': plmn+b'\xff\xfe\xff', 'rau_status': 1}, 14
    elif kind == 'eps':
        ef, value, size = usim.EF_EPSLOCI(), {'guti': b'\x0b\xf6'+b'\xff'*10, 'last_visited_registered_tai': plmn+b'\xff\xfe', 'eps_update_status': 'not_updated'}, 18
    elif kind == '5gs':
        ef, value, size = usim.EF_5GS3GPPLOCI(), {'5g_guti': b'\xff'*13, 'last_visited_registered_tai_in_5gs': plmn+b'\xff\xff\xfe', '5gs_update_status': 'not_updated'}, 20
    else:
        raise ValueError('Location kind must be loci, psloci, eps or 5gs.')
    if length != size:
        raise ValueError(f'{kind} requires a {size}-byte file; found {length}.')
    return ef.encode_hex(value, total_len=length).lower()


def service_names(table: str) -> dict[int, str]:
    """Return a copy of pySim's complete UST, IST or EST service name table."""
    tables = {'UST': usim.EF_UST_map, 'IST': isim.EF_IST_map, 'EST': usim.EF_EST_map}
    if table.upper() not in tables:
        raise ValueError('Service table must be UST, IST or EST.')
    return dict(tables[table.upper()])


def service_table_set(raw: str, enable: Iterable[int], disable: Iterable[int]) -> str:
    """Set/clear service bits without extending the actual EF length."""
    data = bytearray(hex_bytes(raw))
    on, off = set(enable), set(disable)
    if on & off:
        raise ValueError('A service cannot be both enabled and disabled.')
    for service in on | off:
        if not isinstance(service, int) or not 1 <= service <= len(data)*8:
            raise ValueError(f'Service {service} is outside this {len(data)}-byte table (services 1–{len(data)*8}).')
        index, bit = divmod(service - 1, 8)
        if service in on:
            data[index] |= 1 << bit
        else:
            data[index] &= ~(1 << bit)
    return data.hex()


_ISIM = {'impi': (isim.EF_IMPI, 'nai'), 'impu': (isim.EF_IMPU, 'impu'),
         'domain': (isim.EF_DOMAIN, 'domain'), 'pcscf': (isim.EF_PCSCF, 'pcscf_address')}


def encode_isim(kind: str, value: str, length: int | None = None) -> str:
    """Encode an ISIM UTF-8 identity or typed P-CSCF address as a BER TLV."""
    if kind not in _ISIM:
        raise ValueError('ISIM kind must be impi, impu, domain or pcscf.')
    cls, field = _ISIM[kind]
    content: Any = value
    if kind == 'pcscf':
        try:
            address = ipaddress.ip_address(value)
            address_type = 'IPv4' if address.version == 4 else 'IPv6'
        except ValueError:
            address_type = 'FQDN'
        content = {'type_of_address': address_type, 'address': value}
    ef = cls()
    encoded = (ef.encode_record_hex({field: content}, 1) if kind in ('impu', 'pcscf')
               else ef.encode_hex({field: content}))
    return pad_file(encoded, length)


def decode_isim(kind: str, raw: str) -> str:
    """Decode one ISIM TLV, accepting FF padding after the TLV."""
    if kind not in _ISIM:
        raise ValueError('ISIM kind must be impi, impu, domain or pcscf.')
    hex_bytes(raw)
    cls, field = _ISIM[kind]
    ef = cls()
    value = (ef.decode_record_hex(raw, 1) if kind in ('impu', 'pcscf') else ef.decode_hex(raw))[field]
    return value['address'] if kind == 'pcscf' else value


def encode_impi(value: str, length: int | None = None) -> str:
    """Encode EF.IMPI."""
    return encode_isim('impi', value, length)


def decode_impi(raw: str) -> str:
    """Decode EF.IMPI."""
    return decode_isim('impi', raw)


def encode_impu(value: str, length: int | None = None) -> str:
    """Encode one EF.IMPU record."""
    return encode_isim('impu', value, length)


def decode_impu(raw: str) -> str:
    """Decode one EF.IMPU record."""
    return decode_isim('impu', raw)


def encode_domain(value: str, length: int | None = None) -> str:
    """Encode EF.DOMAIN."""
    return encode_isim('domain', value, length)


def decode_domain(raw: str) -> str:
    """Decode EF.DOMAIN."""
    return decode_isim('domain', raw)


def encode_pcscf(value: str, length: int | None = None) -> str:
    """Encode one EF.P-CSCF record."""
    return encode_isim('pcscf', value, length)


def decode_pcscf(raw: str) -> str:
    """Decode one EF.P-CSCF record."""
    return decode_isim('pcscf', raw)


def encode_suci_calc_info(protection_schemes: Iterable[Mapping[str, Any]],
                          hn_keys: Iterable[Mapping[str, Any]], length: int | None = None) -> str:
    """Encode pySim-shaped SUCI scheme/key dictionaries, validating references."""
    schemes = [dict(x) for x in protection_schemes]
    keys = [dict(x) for x in hn_keys]
    ids = set()
    for key in keys:
        ident = key['hnet_pubkey_identifier']
        if not isinstance(ident, int) or not 0 <= ident <= 255 or ident in ids:
            raise ValueError('Home-network key identifiers must be unique octets.')
        ids.add(ident)
        key['hnet_pubkey'] = hex_bytes(key['hnet_pubkey']) if isinstance(key['hnet_pubkey'], str) else bytes(key['hnet_pubkey'])
        if len(key['hnet_pubkey']) not in (32, 33):
            raise ValueError('A SUCI public key must be 32 bytes (A) or 33 bytes (B).')
    priorities = set()
    for i, scheme in enumerate(schemes):
        scheme.setdefault('priority', i)
        if scheme['priority'] in priorities:
            raise ValueError('Protection scheme priorities must be unique.')
        priorities.add(scheme['priority'])
        ident, index = scheme['identifier'], scheme['key_index']
        if ident not in (0, 1, 2):
            raise ValueError('SUCI protection scheme must be 0 (null), 1 (A) or 2 (B).')
        if not isinstance(index, int) or not 0 <= index <= len(keys):
            raise ValueError('SUCI key_index is a one-based index into the public key list.')
        if ident and not index:
            raise ValueError('A protected SUCI scheme requires a public key index.')
        if ident:
            public = keys[index-1]['hnet_pubkey']
            if len(public) != (32 if ident == 1 else 33) or (ident == 2 and public[0] not in (2, 3)):
                raise ValueError('Public key encoding does not match the SUCI protection scheme.')
    encoded = usim.EF_SUCI_Calc_Info().encode_hex({'prot_scheme_id_list': schemes, 'hnet_pubkey_list': keys})
    return pad_file(encoded, length)


def decode_suci_calc_info(raw: str) -> dict[str, Any]:
    """Decode SUCI calculation info, with public keys represented as hex."""
    hex_bytes(raw)
    value = usim.EF_SUCI_Calc_Info().decode_hex(raw)
    for key in value['hnet_pubkey_list']:
        key['hnet_pubkey'] = bytes(key['hnet_pubkey']).hex()
    return value


def encode_routing_indicator(value: str, raw: str = 'ffffffff') -> str:
    """Encode a 1–4 digit routing indicator, retaining the two RFU octets."""
    _digits(value, range(1, 5), 'Routing indicator')
    data = hex_bytes(raw, 4)
    return usim.EF_Routing_Indicator().encode_hex({'routing_indicator': value, 'rfu': data[2:]}).lower()


def decode_routing_indicator(raw: str) -> str:
    """Decode EF.Routing_Indicator."""
    hex_bytes(raw, 4)
    return usim.EF_Routing_Indicator().decode_hex(raw)['routing_indicator']
