"""Small independent, in-memory protocol doubles. All keys are synthetic."""
from datetime import datetime, timezone
from netlabs_sim_studio.api import (
    AdmConfirmationRequired, AdmFailed, AdmStatus, ApplyResult, AuthResponse,
    Capability, CapabilityState, CardInfo, ChangeSet, ConfirmationRequired,
    FileValue, PinStatus, ReaderInfo, Snapshot,
)


class FakeSession:
    def __init__(self, profile='sysmo-sja2'):
        self.info = CardInfo(ReaderInfo(0, 'Identiv test reader (fake)', True), '3B9F96801FC7', '898821100000000001', profile, 'sysmoISIM-SJA2 · fake', ['ADF.USIM', 'ADF.ISIM'], profile == 'sysmo-sja5')
        self.adm = AdmStatus(False, None)
        self.verify_calls = 0
        self.closed = False
        self.log = []
        self.listeners = []
        values = {'IMSI': {'imsi': '001010000000102'}, 'SPN': {'spn': 'netLabs!UG-5G', 'display_condition': 0}, 'AD': {'mnc_length': 2}, 'LOCI': {'update_status': 'LA not allowed'}, 'UST': {'enabled': [1, 2, 27]}}
        self.snap = Snapshot(self.info.iccid, profile, self.info.atr, datetime.now(timezone.utc).isoformat(), 'test', {f'MF/ADF.USIM/EF.{k}': FileValue(f'MF/ADF.USIM/EF.{k}', 'transparent', '00' * 12, decoded=v, access={'read': 'ALW', 'update': 'ADM1'}) for k, v in values.items()})

    def capabilities(self):
        return [CapabilityState(c, c not in {Capability.WRITE_ICCID, Capability.DF_5GS, Capability.WRITE_SUCI, Capability.TUAK}, 'This fake profile does not support this feature.' if c in {Capability.WRITE_ICCID, Capability.DF_5GS, Capability.WRITE_SUCI, Capability.TUAK} else '') for c in Capability]

    def read_all(self, progress=None):
        if progress:
            progress(1, 1, 'MF/ADF.USIM/EF.IMSI')
        return self.snap

    def read_file(self, path):
        return self.snap.files[path]

    def list_tree(self):
        return list(self.snap.files)

    def adm_status(self):
        return self.adm

    def adm_apdu_preview(self, adm, fmt):
        return '00 20 00 0A 08 ** ** ** ** ** ** ** **'

    def verify_adm(self, adm, fmt, *, confirmed=False):
        self.verify_calls += 1
        if (self.adm.remaining is None or self.adm.remaining <= 3) and not confirmed:
            raise AdmConfirmationRequired('Confirmation required.')
        if adm != '12345678':
            self.adm.remaining = 2
            raise AdmFailed('ADM verification failed.', 2)
        self.adm = AdmStatus(True, self.adm.remaining, known_good_format=fmt)
        return self.adm

    def pin_status(self, ref):
        return PinStatus(ref, True, False, 3, 10)

    def verify_pin(self, ref, pin):
        return PinStatus(ref, True, True, 3, 10)

    def change_pin(self, ref, old, new):
        return self.verify_pin(ref, new)

    def set_pin_enabled(self, ref, pin, enabled):
        return PinStatus(ref, enabled, True, 3, 10)

    def unblock_pin(self, ref, puk, new_pin):
        return self.verify_pin(ref, new_pin)

    def apply(self, changes, *, confirmed=False):
        if not confirmed:
            raise ConfirmationRequired('Confirm writes.')
        return ApplyResult(True, list(changes.changes), pre_snapshot_path='/tmp/fake-snapshot.json', verified=True)

    def restore_plan(self, snapshot):
        return ChangeSet('Restore', [])

    def authenticate(self, rand, autn, app='USIM'):
        return AuthResponse('9000', 'mac_failure')

    def send_apdu(self, apdu_hex):
        return '', '9000'

    def apdu_log(self):
        return self.log[:]

    def subscribe_apdu(self, cb):
        self.listeners.append(cb)
        return lambda: self.listeners.remove(cb) if cb in self.listeners else None

    def close(self):
        self.closed = True


class FakeService:
    def __init__(self):
        self.card = FakeSession()
        self.callback = None

    def list_readers(self):
        return [self.card.info.reader]

    def available_profiles(self):
        return [('sysmo-sja2', 'sysmoISIM-SJA2'), ('eastcompeace', 'Eastcompeace'), ('generic', 'Generic')]

    def connect(self, reader_index, profile_override=None):
        return self.card

    def watch(self, callback):
        self.callback = callback
        return lambda: None


class FakeVault:
    """Synthetic unlocked vault for GUI wiring tests only."""
    enabled = True
    unlocked = True

    def __init__(self):
        self.rows = {}

    def get(self, iccid):
        return self.rows.get(iccid)

    def put(self, value):
        self.rows[value.iccid] = value

    def list(self):
        return list(self.rows)

    def lock(self):
        self.unlocked = False

    def unlock(self, passphrase):
        self.unlocked = True

    def delete(self, iccid):
        self.rows.pop(iccid, None)

    def set_enabled(self, on, passphrase=None, *, wipe=False):
        self.enabled = on
        if wipe:
            self.rows.clear()
