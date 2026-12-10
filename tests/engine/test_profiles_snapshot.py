from dataclasses import replace
import json
import os
import pytest
from netlabs_sim_studio.api import AdmFormat, Capability as C, FileValue, NotAllowed
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.engine.profiles import detect
from netlabs_sim_studio.engine.profiles.base import USIM, ISIM, FIVEG, SYSTEM
from netlabs_sim_studio.engine import snapshot


@pytest.mark.parametrize('profile', ['sysmo-sja2', 'sysmo-sja5', 'eastcompeace', 'generic'])
def test_profile_fake_read_coverage(profile):
    s = FakeCardService({0: profile}).connect(0)
    progress = []
    snap = s.read_all(lambda done, total, path: progress.append((done, total, path)))
    assert s.info.profile_id == profile
    assert len(progress) == len(snap.files) == (40 if profile.startswith('sysmo') else 32)
    assert progress[-1][:2] == (len(snap.files), len(snap.files))
    json.dumps({p: f.decoded for p, f in snap.files.items()})
    assert snap.files[USIM + 'EF.IMSI'].decoded['imsi'].startswith('00101000000')
    assert snap.files[USIM + 'EF.SPN'].decoded['spn'] == 'netLabs!UG-5G'
    assert all(f.raw is None and f.decoded is None and f.records is None for f in snap.files.values() if f.secret)
    if profile == 'eastcompeace':
        assert len(snap.files[USIM + 'EF.UST'].raw) == 24
        assert snap.files[USIM + 'EF.LOCI'].decoded['lu_status'] == 3
        assert snap.files[USIM + 'EF.EHPLMN'].sw == '6a82'
    if profile.startswith('sysmo'):
        assert not snap.files[ISIM + 'EF.IMPI'].error
        assert len(snap.files[ISIM + 'EF.IST'].raw) == (6 if profile == 'sysmo-sja5' else 4)
    else:
        assert snap.files[ISIM + 'EF.IMPI'].error
    assert bool(snap.files[FIVEG + 'EF.SUCI_Calc_Info'].error) == (profile != 'sysmo-sja5')
    states = {state.capability: state for state in s.capabilities()}
    assert not states[C.CREATE_FILES].available
    if profile == 'sysmo-sja2':
        assert not states[C.DF_5GS].available and '6982' in states[C.DF_5GS].reason
    if profile == 'eastcompeace':
        assert not states[C.WRITE_AUTH_KEYS].available and 'probe read-only' in states[C.WRITE_AUTH_KEYS].reason
        assert not states[C.WRITE_EHPLMN].available
    assert states[C.TUAK].available == (profile == 'sysmo-sja5')


def test_generic_unknown_arr_denies():
    s = FakeCardService({0: 'generic'}).connect(0)
    s._io.state.files[USIM + 'EF.ACC'].access = {}
    assert not next(x for x in s.capabilities() if x.capability == C.WRITE_ACC).available


def test_detection():
    assert detect('8988211001', '', {'system': True, 'isim': True}).id == 'sysmo-sja2'
    assert detect('8988211001', '', {'system': True, 'fiveg': True}).id == 'sysmo-sja5'
    assert detect('8925621234', '', {}).id == 'eastcompeace'
    assert detect(None, '0000', {}).id == 'generic'
    from pySim.sysmocom_sja2 import SysmocomSJA5
    assert detect(None, SysmocomSJA5._atrs[0], {}).id == 'sysmo-sja5'
    assert detect('892562', '', {}, 'generic').id == 'generic'
    s = FakeCardService({0: 'eastcompeace'}).connect(0, 'generic')
    assert s.info.profile_overridden
    with pytest.raises(ValueError):
        detect(None, '', {}, 'invalid')


def test_eastcompeace_probe_is_read_only():
    s = FakeCardService({0: 'eastcompeace'}).connect(0)
    s.profile.probe_read_only(s)
    assert all(e.command[2:4] == 'A4' for e in s.apdu_log())


def test_snapshot_roundtrip_restore_and_diff(tmp_path):
    s = FakeCardService({0: 'sysmo-sja2'}).connect(0)
    original = s.read_all()
    path = snapshot.save(original)
    loaded = snapshot.load(path)
    assert loaded == replace(original, files={p: v for p, v in original.files.items() if not v.secret})
    assert snapshot.list_snapshots(s.info.iccid) == [path]
    if os.name != 'nt':
        assert path.stat().st_mode & 0o777 == 0o600
    s.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
    s._io.state.files[USIM + 'EF.ACC'].raw = '0002'
    s._io.state.files[ISIM + 'EF.IMPU'].records[0] = '00' * 128
    changed = s.read_all()
    differences = snapshot.diff(original, changed)
    assert {p for p, _, _ in differences} == {USIM + 'EF.ACC', ISIM + 'EF.IMPU#1'}
    plan = s.restore_plan(loaded)
    assert {c.path for c in plan.changes} == {USIM + 'EF.ACC', ISIM + 'EF.IMPU'}
    assert all(c.old_raw and c.requires for c in plan.changes)
    assert s.apply(plan, confirmed=True).ok
    assert snapshot.diff(original, s.read_all()) == []
    with pytest.raises(NotAllowed):
        s.restore_plan(replace(loaded, iccid='123'))


def test_snapshot_import_excludes_secret(tmp_path):
    s = FakeCardService({0: 'generic'}).connect(0)
    snap = s.read_all()
    snap.files[SYSTEM + 'EF.SIM_AUTH_KEY'] = FileValue(SYSTEM + 'EF.SIM_AUTH_KEY', raw='cafebabe')
    path = snapshot.save(snap)
    assert 'cafebabe' not in path.read_text()
    data = json.loads(path.read_text())
    data['files'][SYSTEM + 'EF.SIM_AUTH_KEY'] = {'path': SYSTEM + 'EF.SIM_AUTH_KEY', 'raw': 'cafebabe'}
    path.write_text(json.dumps(data))
    assert SYSTEM + 'EF.SIM_AUTH_KEY' not in snapshot.load(path).files
    with pytest.raises(ValueError):
        snapshot.list_snapshots('../escape')


def test_reconnect_keeps_contents_and_counter():
    service = FakeCardService({2: 'eastcompeace'})
    s = service.connect(2)
    s.verify_adm('abcd1234', AdmFormat.ASCII_UPPER)
    s._io.state.files[USIM + 'EF.ACC'].raw = '0008'
    s.close()
    next_session = service.connect(2)
    assert not next_session.adm_status().verified
    assert next_session.adm_status().known_good_format == AdmFormat.ASCII_UPPER
    assert next_session.read_file(USIM + 'EF.ACC').raw == '0008'


@pytest.mark.parametrize('content', ['not JSON', '[]', '{}', '{"iccid":"123","files":[]}'])
def test_invalid_snapshot_has_readable_error(tmp_path, content):
    path = tmp_path / 'bad.json'
    path.write_text(content)
    with pytest.raises(ValueError, match='Snapshot file has invalid'):
        snapshot.load(path)
