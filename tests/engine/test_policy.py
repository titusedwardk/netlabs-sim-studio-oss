from dataclasses import asdict
import json

import pytest
from netlabs_sim_studio.api import (
    AdmBlocked, AdmConfirmationRequired, AdmFailed, AdmFormat, CardRemoved,
    CardService, CardSession, Capability, Change, ChangeSet, ConfirmationRequired,
    NotAllowed, PinRef,
)
from netlabs_sim_studio.engine.fake import FakeCardService, TEST_K, TEST_OPC
from netlabs_sim_studio.engine.io import CardIOError
from netlabs_sim_studio.engine.profiles.base import USIM, SYSTEM, ISIM
from netlabs_sim_studio.engine import snapshot


@pytest.fixture
def session():
    return FakeCardService({0: 'sysmo-sja2'}).connect(0)


def unlock(session):
    return session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)


def change(path=USIM + 'EF.ACC', new='0002', old='0001', **kwargs):
    return Change(path, new, old, **kwargs)


def attempts(session):
    return [entry for entry in session.apdu_log() if entry.command.startswith('0020000A08')]


def test_protocols(session):
    assert isinstance(session, CardSession)
    assert isinstance(FakeCardService({}), CardService)


def test_unknown_needs_confirmation_without_attempt(session):
    assert session.adm_status().remaining is None
    with pytest.raises(AdmConfirmationRequired):
        session.verify_adm('12345678', AdmFormat.ASCII)
    assert attempts(session) == []
    assert unlock(session).verified
    assert len(attempts(session)) == 1
    assert session.adm_status().known_good_format == AdmFormat.ASCII


@pytest.mark.parametrize('remaining', [1, 2, 3])
def test_low_retry_needs_confirmation(remaining):
    s = FakeCardService({0: 'eastcompeace'}).connect(0)
    s._io.state.adm_remaining = remaining
    with pytest.raises(AdmConfirmationRequired):
        s.verify_adm('abcd1234', AdmFormat.ASCII_UPPER)
    assert not attempts(s)
    assert s._io.state.adm_remaining == remaining


def test_no_retry_counter_and_block():
    s = FakeCardService({0: 'eastcompeace'}).connect(0)
    assert s.adm_status().remaining == 10
    with pytest.raises(AdmFailed) as failure:
        s.verify_adm('abcd1234', AdmFormat.ASCII)
    assert failure.value.remaining == 9
    assert len(attempts(s)) == 1
    assert s.verify_adm('abcd1234', AdmFormat.ASCII_UPPER).verified
    assert s.adm_status().remaining == 10
    s._io.state.adm_remaining = 1
    with pytest.raises(AdmFailed) as failure:
        s.verify_adm('bad', AdmFormat.ASCII, confirmed=True)
    assert failure.value.remaining == 0
    assert len(attempts(s)) == 3
    with pytest.raises(AdmBlocked):
        s.verify_adm('abcd1234', AdmFormat.ASCII_UPPER, confirmed=True)
    assert len(attempts(s)) == 3


def test_actual_6983_no_retry(session, monkeypatch):
    original = session._io.transmit
    def transmit(apdu):
        if len(apdu) > 8:
            session._io._reply(apdu, sw='6983')
            return '', '6983'
        return original(apdu)
    monkeypatch.setattr(session._io, 'transmit', transmit)
    with pytest.raises(AdmBlocked):
        unlock(session)
    assert len(attempts(session)) == 1


def test_confirm_and_adm_gates(session, tmp_path):
    plan = ChangeSet('test', [change()])
    with pytest.raises(ConfirmationRequired):
        session.apply(plan)
    result = session.apply(plan, confirmed=True)
    assert not result.ok and 'ADM' in result.error
    assert not list(tmp_path.rglob('*.json'))
    assert session.read_file(USIM + 'EF.ACC').raw == '0001'


def test_apply_snapshot_readback_audit(session, tmp_path):
    unlock(session)
    plan = ChangeSet('test', [change(), change(USIM + 'EF.AD', '00000003', '00000002')])
    result = session.apply(plan, confirmed=True)
    assert result.ok and result.verified and result.applied == plan.changes
    before = snapshot.load(result.pre_snapshot_path)
    assert before.files[USIM + 'EF.ACC'].raw == '0001'
    assert session.read_file(USIM + 'EF.ACC').raw == '0002'
    audit = [json.loads(line) for line in next((tmp_path / 'audit').glob('*.jsonl')).read_text().splitlines()]
    assert [(x['path'], x['old'], x['new']) for x in audit] == [(c.path, c.old_raw, c.new_raw) for c in plan.changes]
    second = session.apply(ChangeSet('second', [change(new='0003', old='0002')]), confirmed=True)
    assert second.pre_snapshot_path == result.pre_snapshot_path
    assert len(snapshot.list_snapshots(session.info.iccid)) == 1
    # Each UPDATE is followed by SELECT and READ before the next UPDATE.
    commands = [e.command[2:4] for e in session.apdu_log()]
    updates = [i for i, ins in enumerate(commands) if ins == 'D6']
    assert all(commands[i + 1:i + 3] == ['A4', 'B0'] for i in updates)


def test_stale_snapshot_stops_before_write(session):
    unlock(session)
    result = session.apply(ChangeSet('stale', [change(old='ffff'), change(USIM + 'EF.AD', '00000003')]), confirmed=True)
    assert not result.ok and 'changed since snapshot' in result.error
    assert not any(e.command[2:4] == 'D6' for e in session.apdu_log())
    assert result.pre_snapshot_path is None


def test_stop_at_first_failure(session, monkeypatch):
    unlock(session)
    original = session._io.update_binary
    calls = []
    def update(raw):
        calls.append(raw)
        if len(calls) == 2:
            raise CardIOError('6982')
        original(raw)
    monkeypatch.setattr(session._io, 'update_binary', update)
    changes = [change(), change(USIM + 'EF.AD', '00000003', '00000002'), change(USIM + 'EF.EST', '01', '00')]
    result = session.apply(ChangeSet('failure', changes), confirmed=True)
    assert not result.ok and result.applied == changes[:1] and result.failed == changes[1]
    assert not result.verified and calls == ['0002', '00000003']
    assert '6982' in result.error


def test_readback_mismatch_stops(session, monkeypatch, tmp_path):
    unlock(session)
    monkeypatch.setattr(session._io, 'update_binary', lambda raw: None)
    result = session.apply(ChangeSet('mismatch', [change(), change(USIM + 'EF.AD', '00000003')]), confirmed=True)
    assert not result.ok and not result.applied and 'Read-back' in result.error
    assert 'verification_or_audit_failed' in next((tmp_path / 'audit').glob('*.jsonl')).read_text()


def test_record_update(session):
    unlock(session)
    path = ISIM + 'EF.IMPU'
    old = session.read_file(path).records[0]
    new = old.replace('7369703a', '7469703a', 1)
    result = session.apply(ChangeSet('record', [Change(path, new, old, record=1)]), confirmed=True)
    assert result.ok and session.read_file(path).records == [new]


@pytest.mark.parametrize('modification', [
    Change(USIM + 'EF.ACC', '01'), Change(USIM + 'EF.ACC', 'zzzz'),
    Change(USIM + 'EF.ACC', '0001', record=1), Change('MF/unknown', '0001'),
    Change('MF/EF.ICCID', '00' * 10, requires=Capability.WRITE_ACC),
    Change(USIM + 'EF.ACC', '0001', requires=Capability.DF_5GS),
])
def test_bad_changes_cannot_write(session, modification):
    unlock(session)
    assert not session.apply(ChangeSet('bad', [modification]), confirmed=True).ok
    assert not any(e.command[2:4] in ('D6', 'DC') for e in session.apdu_log())


def test_ust_absent_files_guard(session):
    unlock(session)
    path = USIM + 'EF.UST'
    raw = bytearray.fromhex(session.read_file(path).raw)
    raw[15] |= 2
    result = session.apply(ChangeSet('unsafe services', [Change(path, raw.hex())]), confirmed=True)
    assert not result.ok and '122–125' in result.error


def test_secret_masking_every_output(session, tmp_path, capsys, caplog):
    delivered = []
    unsubscribe = session.subscribe_apdu(delivered.append)
    with pytest.raises(NotAllowed):
        session.read_file(SYSTEM + 'EF.USIM_AUTH_KEY')
    unlock(session)
    session.verify_pin(PinRef.PIN1, '1234')
    session.change_pin(PinRef.PIN1, '1234', '4321')
    file = session.read_file(SYSTEM + 'EF.USIM_AUTH_KEY')
    assert file.secret and TEST_K in file.raw
    new = '14' + '11' * 16 + '22' * 16
    result = session.apply(ChangeSet('sensitive', [Change(file.path, new, file.raw)]), confirmed=True)
    assert result.ok
    snap = session.read_all()
    assert file.path not in snap.files
    # Defense in depth when an external producer includes a secret FileValue.
    snap.files[file.path] = file
    snapshot.save(snap)
    persisted = '\n'.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
    logged = json.dumps([asdict(e) for e in session.apdu_log() + delivered])
    output = persisted + logged + str(capsys.readouterr()) + caplog.text
    for secret in (TEST_K, TEST_OPC, new, '3132333435363738', '31323334ffffffff', '34333231ffffffff'):
        assert secret.lower() not in output.lower()
    unsubscribe()
    unsubscribe()
    assert all('**' in e.command or not e.masked for e in delivered if len(e.command) > 10)


def test_log_copies_and_bad_subscriber(session):
    session.subscribe_apdu(lambda _: (_ for _ in ()).throw(ValueError('unavailable UI')))
    unlock(session)
    entries = session.apdu_log()
    entries[-1].command = 'corrupt'
    assert session.apdu_log()[-1].command != 'corrupt'


def test_pins_and_unblock(session):
    assert session.pin_status(PinRef.PIN1).remaining == 3
    assert session.verify_pin(PinRef.PIN1, '1234').verified
    assert session.change_pin(PinRef.PIN1, '1234', '4321').verified
    assert session.set_pin_enabled(PinRef.PIN1, '4321', False).enabled is False
    assert session.set_pin_enabled(PinRef.PIN1, '4321', True).enabled is True
    for count in (2, 1, 0):
        with pytest.raises(CardIOError):
            session.verify_pin(PinRef.PIN1, '0000')
        assert session.pin_status(PinRef.PIN1).remaining == count
    assert session.unblock_pin(PinRef.PIN1, '12345678', '2468').verified
    assert session.verify_pin(PinRef.PIN1, '2468').verified


@pytest.mark.parametrize('pin', ['123', '123456789', 'abcd', '１２３４'])
def test_pin_validation(session, pin):
    with pytest.raises(ValueError):
        session.verify_pin(PinRef.PIN1, pin)


def test_console_cannot_bypass_policy(session):
    for apdu in ('0020000a083132333435363738', '00d60000020000', '80e0000000', '00b0000000'):
        with pytest.raises(NotAllowed):
            session.send_apdu(apdu)
    assert session.send_apdu('00 a4 00 04 02 3f00 00') == ('', '9000')
    unlock(session)
    session.read_file(USIM + 'EF.ACC')
    assert session.send_apdu('00b0000002') == ('0001', '9000')
    assert session.apdu_log()[-1].response == '0001'


def test_close_idempotent(session):
    session.close()
    session.close()
    with pytest.raises(CardRemoved):
        session.read_all()


def test_declared_secret_file_excluded_from_later_snapshots(session, tmp_path):
    unlock(session)
    result = session.apply(ChangeSet('declared secret', [change(secret=True)]), confirmed=True)
    assert result.ok
    assert USIM + 'EF.ACC' not in snapshot.load(result.pre_snapshot_path).files
    presence = session.read_all().files[USIM + 'EF.ACC']
    assert presence.secret and presence.raw is None and presence.decoded is None
    assert session.read_file(USIM + 'EF.ACC').secret


def test_numeric_file_read_is_conservatively_secret(session):
    with pytest.raises(NotAllowed):
        session.read_file('MF/ADF.USIM/af20')


def test_arr_pin_protected_write():
    s = FakeCardService({0: 'generic'}).connect(0)
    s._io.state.files[USIM + 'EF.ACC'].access = {'read': 'ALW', 'update': 'PIN1'}
    state = next(c for c in s.capabilities() if c.capability == Capability.WRITE_ACC)
    assert state.available and not state.needs_adm
    plan = ChangeSet('PIN protected', [change()])
    assert not s.apply(plan, confirmed=True).ok
    assert s.verify_pin(PinRef.PIN1, '1234').verified
    assert s.apply(plan, confirmed=True).ok


def test_value_error_from_adapter_never_exposes_payload(session, monkeypatch):
    unlock(session)
    def bad_update(raw):
        raise ValueError('expected secret ' + TEST_K)
    monkeypatch.setattr(session._io, 'update_binary', bad_update)
    result = session.apply(ChangeSet('fail', [change()]), confirmed=True)
    assert not result.ok and TEST_K not in result.error


def test_snapshot_failure_prevents_any_write(session, monkeypatch):
    unlock(session)
    def no_space(_):
        raise OSError('Disk full')
    monkeypatch.setattr(snapshot, 'save', no_space)
    assert not session.apply(ChangeSet('no space', [change()]), confirmed=True).ok
    assert session.read_file(USIM + 'EF.ACC').raw == '0001'
    assert not any(e.command[2:4] == 'D6' for e in session.apdu_log())


def test_bad_puk_updates_puk_status_only(session):
    before = session.pin_status(PinRef.PIN1).remaining
    with pytest.raises(CardIOError):
        session.unblock_pin(PinRef.PIN1, '00000000', '2468')
    status = session.pin_status(PinRef.PIN1)
    assert status.remaining == before and status.puk_remaining == 9


def test_fake_latency(monkeypatch):
    delays = []
    monkeypatch.setenv('NETLABS_SIM_STUDIO_FAKE_LATENCY', '0.01')
    monkeypatch.setattr('netlabs_sim_studio.engine.fake.time.sleep', delays.append)
    s = FakeCardService({0: 'generic'}).connect(0)
    s.adm_status()
    assert delays == [0.01, 0.01]


@pytest.mark.parametrize('value', ['-1', 'nan', 'inf', 'bad', '10'])
def test_fake_bad_latency(monkeypatch, value):
    monkeypatch.setenv('NETLABS_SIM_STUDIO_FAKE_LATENCY', value)
    with pytest.raises(ValueError, match='Fake latency'):
        FakeCardService({0: 'generic'}).connect(0)


def test_log_subscriber_cannot_change_selection_during_write(session):
    unlock(session)
    failures = []
    def callback(_):
        for fn in (lambda: session.read_file(USIM + 'EF.AD'), session.close):
            try:
                fn()
            except NotAllowed:
                failures.append(True)
    stop = session.subscribe_apdu(callback)
    result = session.apply(ChangeSet('one transaction', [change()]), confirmed=True)
    stop()
    assert result.ok and failures
    assert session.read_file(USIM + 'EF.ACC').raw == '0002'
    assert session.read_file(USIM + 'EF.AD').raw == '00000002'


def test_failed_write_attempt_has_audit_record(session, monkeypatch, tmp_path):
    unlock(session)
    def fail(_):
        raise CardIOError('6581')
    monkeypatch.setattr(session._io, 'update_binary', fail)
    result = session.apply(ChangeSet('attempt', [change()]), confirmed=True)
    assert not result.ok and 'may be partial' in result.error
    assert 'write_failed_or_partial' in next((tmp_path / 'audit').glob('*.jsonl')).read_text()


def test_capability_io_failure_returns_apply_result(session, monkeypatch):
    def fail():
        raise CardRemoved('No card')
    monkeypatch.setattr(session, 'capabilities', fail)
    result = session.apply(ChangeSet('removed', [change()]), confirmed=True)
    assert not result.ok and result.failed.path == USIM + 'EF.ACC'


def test_returned_metadata_cannot_change_policy(session):
    metadata = session.file_info(USIM + 'EF.ACC')
    metadata.access['update'] = 'ALW'
    assert session.file_info(USIM + 'EF.ACC').access['update'] == 'ADM1'


def test_caller_cannot_mutate_change_during_card_operation(session, monkeypatch):
    unlock(session)
    plan = ChangeSet('stable copy', [change()])
    original = session._io.update_binary
    def update(raw):
        plan.changes[0].new_raw = '0003'
        original(raw)
    monkeypatch.setattr(session._io, 'update_binary', update)
    result = session.apply(plan, confirmed=True)
    assert result.ok and result.applied[0].new_raw == '0002'
    assert session.read_file(USIM + 'EF.ACC').raw == '0002'
