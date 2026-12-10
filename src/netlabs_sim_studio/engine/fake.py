"""Deterministic in-memory cards using exactly the real BaseSession safety policy.

All credentials here are synthetic or public TS 35.208 test-set 1 values.
NETLABS_SIM_STUDIO_FAKE_LATENCY sets optional seconds per fake APDU (0 by default).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hmac
import math
import os
import time
from typing import Any, Callable

from netlabs_sim_studio.api import CardInfo, CardRemoved, ReaderInfo
from .base import BaseSession
from .catalog import canonical, decode, definitions
from .io import CardIOError, FileInfo, Trace
from .profiles import PROFILES, detect
from .profiles.base import FIVEG, ISIM, SYSTEM, USIM, is_secret

TEST_K = '465b5ce8b199b49faa5f0a2ee238a6bc'
TEST_OPC = 'cd63cb71954a9f4e48a5994e37a02baf'


@dataclass
class FakeFile:
    """An EF/DF plus the access rules exposed to the shared policy layer."""
    raw: str | None = None
    records: list[str] | None = None
    access: dict[str, str] = field(default_factory=lambda: {'read': 'ALW', 'update': 'ADM1'})
    structure: str = 'transparent'


@dataclass
class _State:
    profile_id: str
    iccid: str
    files: dict[str, FakeFile]
    adm_value: bytes
    adm_remaining: int = 10
    aka_sqn: dict[str, int] = field(default_factory=dict)
    pins: dict[str, str] = field(default_factory=lambda: {'01': '1234', '81': '5678', '11': '1234'})
    pin_remaining: dict[str, int] = field(default_factory=lambda: {'01': 3, '81': 3, '11': 3})
    puks: dict[str, str] = field(default_factory=lambda: {'01': '12345678', '81': '87654321', '11': '12345678'})
    puk_remaining: dict[str, int] = field(default_factory=lambda: {'01': 10, '81': 10, '11': 10})
    enabled: dict[str, bool] = field(default_factory=lambda: {'01': True, '81': True, '11': False})


def _make_state(profile_id: str) -> _State:
    from pySim.utils import enc_iccid, enc_imsi
    iccid = {'sysmo-sja2': '8988211000000000017', 'sysmo-sja5': '8988211000000000025',
             'eastcompeace': '8925620000000000011', 'generic': '8900000000000000033'}[profile_id]
    imsi = '00101000000' + {'sysmo-sja2': '0017', 'sysmo-sja5': '0025', 'eastcompeace': '0011', 'generic': '0033'}[profile_id]
    files: dict[str, FakeFile] = {}
    def binary(path, raw, access=None):
        files[canonical(path)] = FakeFile(raw.lower(), access=access or {'read': 'ALW', 'update': 'ADM1'})
    def records(path, raw):
        files[canonical(path)] = FakeFile(records=[r.lower() for r in raw], structure='linear_fixed')
    def tlv(text):
        raw = text.encode('utf-8')
        return '80' + f'{len(raw):02x}' + raw.hex()
    binary('MF/EF.ICCID', enc_iccid(iccid), {'read': 'ALW', 'update': 'NEV'})
    binary('MF/EF.PL', '656e')
    binary(USIM + 'EF.IMSI', enc_imsi(imsi))
    binary(USIM + 'EF.AD', '00000002')
    binary(USIM + 'EF.ACC', '0001')
    spn = definitions()[USIM + 'EF.SPN'].encode_hex({'rfu': 0, 'hide_in_oplmn': False, 'show_in_hplmn': True, 'spn': 'netLabs!UG-5G'})
    binary(USIM + 'EF.SPN', spn)
    msisdn = definitions()[USIM + 'EF.MSISDN'].encode_record_hex({'msisdn': '256700000017'}, 1, 34)
    records(USIM + 'EF.MSISDN', [msisdn])
    for name in ('HPLMNwAcT', 'OPLMNwAcT', 'PLMNwAcT'):
        binary(USIM + 'EF.' + name, '00f110c8c0' + 'ff' * 15)
    if profile_id != 'eastcompeace':
        binary(USIM + 'EF.EHPLMN', '00f110' + 'ff' * 9)
    binary(USIM + 'EF.FPLMN', 'ff' * 12)
    binary(USIM + 'EF.LOCI', 'ffffffff00f110fffe00' + ('03' if profile_id == 'eastcompeace' else '01'))
    binary(USIM + 'EF.PSLOCI', 'ff' * 7 + '00f110fffeff' + '01')
    binary(USIM + 'EF.EPSLOCI', 'ff' * 12 + '00f110fffe' + '01')
    ust = bytearray(12 if profile_id == 'eastcompeace' else 17)
    for service in (2, 10, 12, 17, 20, 21, 33, 34, 35, 42, 43, 45, 46, 71):
        ust[(service - 1) // 8] |= 1 << ((service - 1) % 8)
    if profile_id == 'sysmo-sja5':
        ust[15] |= 0x0e  # 122/123/124, SUCI calculation by ME
    binary(USIM + 'EF.UST', ust.hex())
    binary(USIM + 'EF.EST', '00')
    binary(USIM + 'EF.LI', '656e')
    binary(USIM + 'EF.HPPLMN', '01')
    # Read ALW; UPDATE ADM1. Real adapter decodes the same record with EF_ARR.flatten.
    arr = '8001019000800102a40683010a950108'
    records('MF/EF.ARR', [arr])
    records(USIM + 'EF.ARR', [arr])
    if profile_id.startswith('sysmo'):
        domain = 'ims.mnc001.mcc001.3gppnetwork.org'
        binary(ISIM + 'EF.IMPI', tlv(imsi + '@' + domain).ljust(256, 'f'))
        binary(ISIM + 'EF.DOMAIN', tlv(domain).ljust(128, 'f'))
        records(ISIM + 'EF.IMPU', [tlv('sip:' + imsi + '@' + domain).ljust(256, 'f')])
        records(ISIM + 'EF.PCSCF', [tlv('\x00pcscf.' + domain).ljust(256, 'f')])
        binary(ISIM + 'EF.IST', '0f0000' if profile_id == 'sysmo-sja5' else '0f00')
        binary(ISIM + 'EF.AD', '00000002')
        records(ISIM + 'EF.ARR', [arr])
        for path in (USIM + 'EF.USIM_AUTH_KEY', USIM + 'EF.USIM_AUTH_KEY_2G',
                     ISIM + 'EF.ISIM_AUTH_KEY', ISIM + 'EF.ISIM_AUTH_KEY_2G', SYSTEM + 'EF.SIM_AUTH_KEY'):
            material = '14' + TEST_K + TEST_OPC
            if profile_id == 'sysmo-sja5' and path.endswith(('EF.USIM_AUTH_KEY', 'EF.ISIM_AUTH_KEY')):
                material = material.ljust(134, 'f')  # SJA5 capacity for TUAK + 256-bit K
            binary(path, material, {'read': 'ADM1', 'update': 'ADM1'})
        from pySim.sysmocom_sja2 import EF_MILENAGE_CFG, EF_USIM_SQN
        config = {**{f'r{n}': value for n, value in enumerate((64, 0, 32, 64, 96), 1)},
                  **{f'c{n}': value.to_bytes(16, 'big') for n, value in enumerate((0, 1, 2, 4, 8), 1)}}
        binary(SYSTEM + 'EF.MILENAGE_CFG', EF_MILENAGE_CFG().encode_hex(config), {'read': 'ADM1', 'update': 'ADM1'})
        sqn = {'flag1': {'skip_next_sqn_check': False, 'delta_max_check': True,
                        'age_limit_check': False, 'sqn_check': True, 'ind_len': 5},
               'flag2': {'rfu': 0, 'dont_clear_amf_for_macs': False,
                         'aus_concealed': True, 'autn_concealed': True},
               'delta_max': 1 << 33, 'age_limit': 1 << 33, 'freshness': [0] * 32}
        binary(USIM + 'EF.USIM_SQN', EF_USIM_SQN().encode_hex(sqn), {'read': 'ADM1', 'update': 'ADM1'})
    if profile_id == 'sysmo-sja5':
        binary(FIVEG + 'EF.5GS3GPPLOCI', 'ff' * 13 + '00f110ffffff' + '01')
        binary(FIVEG + 'EF.5GSN3GPPLOCI', 'ff' * 13 + '00f110ffffff' + '01')
        binary(FIVEG + 'EF.SUCI_Calc_Info', 'a0020000a100' + 'ff' * 58)
        binary(FIVEG + 'EF.Routing_Indicator', 'f0ffffff')
    for path in list(files):
        parts = path.split('/')
        for n in range(1, len(parts)):
            files.setdefault('/'.join(parts[:n]), FakeFile(structure='df', access={}))
    credential = b'ABCD1234' if profile_id == 'eastcompeace' else b'12345678'
    return _State(profile_id, iccid, files, credential)


class FakeCardIO:
    """Injectable in-memory APDU adapter; counters survive service reconnects."""
    def __init__(self, state: _State) -> None:
        self.state = state
        self.selected = 'MF'
        self.adm_verified = False
        self.trace: Trace = lambda command, response, sw: None
        self.closed = False
        self.pin_verified: set[str] = set()
        try:
            self._latency = float(os.environ.get('NETLABS_SIM_STUDIO_FAKE_LATENCY', '0'))
        except ValueError:
            raise ValueError('Fake latency must be a finite number of seconds.') from None
        if not math.isfinite(self._latency) or not 0 <= self._latency <= 5:
            raise ValueError('Fake latency must be between zero and five seconds.')

    def set_trace(self, trace: Trace) -> None:
        """Install the policy tracer; no raw APDU history is retained here."""
        self.trace = trace

    def _reply(self, command: str, data: str = '', sw: str = '9000') -> tuple[str, str]:
        if self.closed:
            raise CardRemoved('The fake card was removed.')
        if self._latency:
            time.sleep(self._latency)
        self.trace(command, data, sw)
        return data, sw

    def select(self, path: str) -> FileInfo:
        """SELECT an existing simulated file and expose its observed metadata."""
        target = canonical(path)
        file = self.state.files.get(target)
        model = definitions().get(target)
        command = '00a4000402' + (model.fid.lower() if model and model.fid else '3f00') + '00'
        if file is None:
            self._reply(command, sw='6a82')
            raise CardIOError('6a82')
        self.selected = target
        self._reply(command)
        return FileInfo(file.structure, len(file.raw or '') // 2,
                        len(file.records[0]) // 2 if file.records else 0,
                        len(file.records or []), dict(file.access))

    def _readable(self) -> FakeFile:
        file = self.state.files[self.selected]
        if is_secret(self.selected) and not self.adm_verified:
            raise CardIOError('6982')
        return file

    def read_binary(self) -> str:
        """Read the selected transparent EF after enforcing its access condition."""
        file = self._readable()
        if file.raw is None:
            raise CardIOError('6981')
        return self._reply('00b0000000', file.raw)[0]

    def read_record(self, record: int) -> str:
        """Read a 1-based record after enforcing its access condition."""
        file = self._readable()
        if not file.records or not 1 <= record <= len(file.records):
            raise CardIOError('6a83')
        return self._reply(f'00b2{record:02x}0400', file.records[record - 1])[0]

    def _writable(self) -> FakeFile:
        file = self.state.files[self.selected]
        rule = file.access.get('update', 'NEV')
        if rule == 'NEV' or (rule == 'ADM1' and not self.adm_verified):
            raise CardIOError('6982')
        return file

    def update_binary(self, raw: str) -> None:
        """Update the selected EF; BaseSession owns authorization and verification."""
        file = self._writable()
        if file.raw is None or len(raw) != len(file.raw):
            raise CardIOError('6700')
        file.raw = raw
        self._reply(f'00d60000{len(raw) // 2:02x}' + raw)

    def update_record(self, record: int, raw: str) -> None:
        """Update a record through the simulated card access conditions."""
        file = self._writable()
        if file.records is None or not 1 <= record <= len(file.records):
            raise CardIOError('6a83')
        file.records[record - 1] = raw
        self._reply(f'00dc{record:02x}04{len(raw) // 2:02x}' + raw)

    def decode(self, raw: str, record: int | None = None) -> Any:
        """Decode the selected simulated EF with its real pySim class."""
        return decode(self.selected, raw, record)

    def list_tree(self) -> list[str]:
        """List files and directories physically present in this simulated card."""
        return sorted(self.state.files)

    def _verify_adm(self, command: str) -> tuple[str, str]:
        if self.state.adm_remaining == 0:
            return self._reply(command, sw='6983')
        if len(command) == 8:
            sw = '6f00' if self.state.profile_id == 'sysmo-sja2' else f'63c{self.state.adm_remaining:x}'
            return self._reply(command, sw=sw)
        if len(command) != 26 or command[8:10] != '08':
            return self._reply(command, sw='6700')
        if hmac.compare_digest(bytes.fromhex(command[10:]), self.state.adm_value):
            self.adm_verified = True
            self.state.adm_remaining = 10
            return self._reply(command)
        self.adm_verified = False
        self.state.adm_remaining -= 1
        return self._reply(command, sw=f'63c{self.state.adm_remaining:x}')

    def _pin(self, command: str) -> tuple[str, str]:
        ins, ref = command[2:4], command[6:8]
        state = self.state
        if ref not in state.pins:
            return self._reply(command, sw='6a88')
        if len(command) == 8:
            count = state.pin_remaining[ref]
            return self._reply(command, sw=f'63c{count:x}' if count else '6983')
        data = bytes.fromhex(command[10:])
        size = 16 if ins in ('24', '2c') else 8
        if len(data) != size:
            return self._reply(command, sw='6700')
        old = data[:8].rstrip(b'\xff').decode('ascii', errors='replace')
        new = data[8:].rstrip(b'\xff').decode('ascii', errors='replace')
        counters = state.puk_remaining if ins == '2c' else state.pin_remaining
        correct = state.puks[ref] if ins == '2c' else state.pins[ref]
        if counters[ref] == 0:
            return self._reply(command, sw='6983')
        if not hmac.compare_digest(old, correct):
            counters[ref] -= 1
            self.pin_verified.discard(ref)
            return self._reply(command, sw=f'63c{counters[ref]:x}')
        counters[ref] = 10 if ins == '2c' else 3
        if ins in ('24', '2c'):
            state.pins[ref] = new
            state.pin_remaining[ref] = 3
        if ins in ('26', '28'):
            state.enabled[ref] = ins == '28'
        self.pin_verified.add(ref)
        return self._reply(command)

    def _authenticate(self, command: str) -> tuple[str, str]:
        from netlabs_sim_studio.crypto import aka, milenage, xor3g, tuak
        rand, autn = bytes.fromhex(command[12:44]), bytes.fromhex(command[46:78])
        app = self.selected
        key_path = app + ('/EF.ISIM_AUTH_KEY' if app.endswith('ADF.ISIM') else '/EF.USIM_AUTH_KEY')
        material = self.state.files.get(key_path)
        algorithm, key, operator, params = 'milenage', TEST_K, {'opc': TEST_OPC}, {}
        if material and material.raw:
            data = decode(key_path, material.raw)
            algorithm = data['cfg']['algorithm']
            if algorithm not in ('milenage', 'xor', 'tuak'):
                return self._reply(command, sw='6a81')
            key = data['k'] if algorithm == 'tuak' else data['key']
            operator = ({'opc' if data['cfg']['use_opc_instead_of_op'] else 'op': data['op_opc']}
                        if algorithm != 'xor' else {})
            if algorithm == 'tuak':
                config = data['tuak_cfg']
                if config['mac_size'] != 64:
                    return self._reply(command, sw='6a81')
                params = {'res_len': config['res_size'], 'ck_len': config['ck_and_ik_size'],
                          'ik_len': config['ck_and_ik_size'], 'iterations': data['num_of_keccak_iterations']}
            elif data['cfg'].get('only_4bytes_res_in_3g'):
                params['res_len'] = 32
        if algorithm == 'milenage':
            config = self.state.files.get(SYSTEM + 'EF.MILENAGE_CFG')
            if config and config.raw:
                params.update(decode(SYSTEM + 'EF.MILENAGE_CFG', config.raw))
        probe = aka.generate_vector(k=key, **operator, algorithm=algorithm, **params,
                                    sqn=0, amf=autn[6:8].hex(), rand=rand)
        sqn = int.from_bytes(bytes(a ^ b for a, b in zip(autn[:6], probe.ak, strict=False)), 'big')
        vector = aka.generate_vector(k=key, **operator, algorithm=algorithm, **params,
                                     sqn=sqn, amf=autn[6:8].hex(), rand=rand)
        if not hmac.compare_digest(vector.autn, autn):
            return self._reply(command, sw='9862')
        # The fake uses a monotonic freshness window. It emits a real authenticated
        # AUTS for a stale SQN, allowing the entire GUI resynchronisation flow.
        current = self.state.aka_sqn.get(app)
        sqn_file = self.state.files.get(app + '/EF.USIM_SQN')
        sqn_cfg = decode(app + '/EF.USIM_SQN', sqn_file.raw) if sqn_file and sqn_file.raw else None
        checking = sqn_cfg is None or sqn_cfg['flag1']['sqn_check']
        if checking and current is not None and sqn <= current:
            module = {'milenage': milenage, 'xor': xor3g, 'tuak': tuak}[algorithm]
            opc = operator.get('opc')
            if 'op' in operator:
                opc = (tuak.derive_topc(key, operator['op'], iterations=params.get('iterations', 1))
                       if algorithm == 'tuak' else milenage.derive_opc(key, operator['op']))
            sync_params = ({'iterations': params.get('iterations', 1)} if algorithm == 'tuak'
                           else {k: v for k, v in params.items() if k != 'res_len'})
            seq = current.to_bytes(6, 'big')
            ak = module.f5star(key, opc, rand, **sync_params)
            auts = bytes(a ^ b for a, b in zip(seq, ak, strict=False)) + module.f1star(key, opc, rand, seq, b'\0\0', **sync_params)
            return self._reply(command, 'dc0e' + auts.hex())
        self.state.aka_sqn[app] = sqn
        res, ck, ik = vector.xres, vector.ck, vector.ik
        kc = bytes(a ^ b ^ c ^ d for a, b, c, d in zip(ck[:8], ck[8:16], ik[:8], ik[8:16], strict=False))
        return self._reply(command, 'db' + ''.join(f'{len(v):02x}' + v.hex() for v in (res, ck, ik, kc)))

    def transmit_unrestricted(self, apdu: str) -> tuple[str, str]:
        """Run exactly one simulated raw command, including UPDATE BINARY/RECORD."""
        command = apdu.lower()
        ins = command[2:4]
        if ins in ('d6', 'dc') and len(command) >= 10:
            try:
                count = int(command[8:10], 16)
                raw = command[10:10 + count * 2]
                file = self._writable()
                if len(raw) != count * 2:
                    raise CardIOError('6700')
                if ins == 'd6':
                    offset = int(command[4:8], 16) * 2
                    if file.raw is None or offset + len(raw) > len(file.raw):
                        raise CardIOError('6b00')
                    file.raw = file.raw[:offset] + raw + file.raw[offset + len(raw):]
                else:
                    record = int(command[4:6], 16)
                    if not file.records or not 1 <= record <= len(file.records):
                        raise CardIOError('6a83')
                    if len(raw) != len(file.records[record - 1]):
                        raise CardIOError('6700')
                    file.records[record - 1] = raw
                return self._reply(command)
            except CardIOError as exc:
                return self._reply(command, sw=exc.sw)
        return self.transmit(command)

    def transmit(self, apdu: str) -> tuple[str, str]:
        """Simulate raw credential, authentication, and read-only console commands."""
        command = apdu.lower()
        if command.startswith('0020000a'):
            return self._verify_adm(command)
        if command[2:4] in ('20', '24', '26', '28', '2c'):
            return self._pin(command)
        if command.startswith('008800812210') and len(command) == 78:
            return self._authenticate(command)
        if command[2:4] == 'a4':
            target_id = command[10:10 + int(command[8:10], 16) * 2] if len(command) >= 10 else ''
            if target_id == '3f00':
                target = 'MF'
            else:
                parent = self.selected if self.state.files[self.selected].structure == 'df' else self.selected.rsplit('/', 1)[0]
                target = next((p for p, f in definitions().items() if p in self.state.files
                               and ((getattr(f, 'aid', None) == target_id)
                                    or (f.fid and f.fid.lower() == target_id and p.rsplit('/', 1)[0] == parent))), '')
            if target:
                self.selected = target
                return self._reply(command)
            return self._reply(command, sw='6a82')
        if command[2:4] == 'b0':
            return self._reply(command, self._readable().raw or '')
        if command[2:4] == 'b2':
            record = int(command[4:6], 16)
            file = self._readable()
            if file.records and 1 <= record <= len(file.records):
                return self._reply(command, file.records[record - 1])
            return self._reply(command, sw='6a83')
        return self._reply(command, sw='6d00')

    def close(self) -> None:
        """Release this in-memory connection and clear its verification state."""
        self.closed = True
        self.adm_verified = False
        self.pin_verified.clear()


class FakeCardSession(BaseSession):
    """A complete CardSession whose only difference from real sessions is CardIO."""


class FakeCardService:
    """In-memory reader inventory; no smartcard modules or PC/SC contexts are used."""
    def __init__(self, cards: dict[int, str] | None = None) -> None:
        cards = cards if cards is not None else {0: 'sysmo-sja2', 1: 'sysmo-sja5', 2: 'eastcompeace', 3: 'generic'}
        if any(index < 0 or profile not in PROFILES for index, profile in cards.items()):
            raise ValueError('Fake readers require nonnegative indices and known profile IDs.')
        self._cards = {index: _make_state(profile) for index, profile in cards.items()}
        self._watchers: list[Callable[[list[ReaderInfo]], None]] = []

    def list_readers(self) -> list[ReaderInfo]:
        """List deterministic synthetic readers, each with one card present."""
        return [ReaderInfo(i, f'Fake reader {i} ({s.profile_id})', True) for i, s in sorted(self._cards.items())]

    def available_profiles(self) -> list[tuple[str, str]]:
        """Return profile IDs and human-readable names accepted by connect."""
        return [(p.id, p.name) for p in PROFILES.values()]

    def connect(self, reader_index: int, profile_override: str | None = None) -> FakeCardSession:
        """Create a fresh verified-state-free session over persistent in-memory file contents."""
        if reader_index not in self._cards:
            raise CardRemoved('The fake reader or card is absent.')
        state = self._cards[reader_index]
        io = FakeCardIO(state)
        fiveg = state.profile_id == 'sysmo-sja5'
        isim = state.profile_id.startswith('sysmo')
        from pySim.sysmocom_sja2 import SysmocomSJA2, SysmocomSJA5
        atr = SysmocomSJA5._atrs[0] if fiveg else SysmocomSJA2._atrs[0] if isim else '3b00'
        profile = detect(state.iccid, atr, {'system': isim, 'fiveg': fiveg, 'isim': isim}, profile_override)
        reader = next(r for r in self.list_readers() if r.index == reader_index)
        info = CardInfo(reader, atr.upper(), state.iccid, profile.id, profile.name,
                        ['ADF.USIM'] + (['ADF.ISIM'] if isim else []), fiveg, profile_override is not None)
        return FakeCardSession(io, info, profile)

    def watch(self, callback: Callable[[list[ReaderInfo]], None]) -> Callable[[], None]:
        """Deliver the initial fake inventory and return an idempotent unsubscribe function."""
        self._watchers.append(callback)
        callback(self.list_readers())
        def unsubscribe():
            if callback in self._watchers:
                self._watchers.remove(callback)
        return unsubscribe
