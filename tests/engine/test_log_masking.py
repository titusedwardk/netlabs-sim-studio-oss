"""Public APDUs stay useful; credential and secret-file traffic never reaches logs."""
import pytest

from netlabs_sim_studio.api import AdmFormat, Change, ChangeSet
from netlabs_sim_studio.engine.fake import FakeCardService, TEST_K, TEST_OPC
from netlabs_sim_studio.engine.profiles.base import USIM
from netlabs_sim_studio.engine.io import CardIOError


@pytest.fixture
def session():
    session = FakeCardService({0: 'sysmo-sja2'}).connect(0)
    yield session
    session.close()


def test_select_and_public_data_visible_in_stored_and_delivered_logs(session):
    delivered = []
    session.subscribe_apdu(delivered.append)
    session.send_apdu('00 A4 00 04 02 3F 00')
    select = delivered[-1]
    assert select.command == '00A40004023F00' and not select.masked
    value = session.read_file(USIM + 'EF.SPN')
    assert delivered[-1].response == value.raw and not delivered[-1].masked
    session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
    session.read_file(USIM + 'EF.ACC')
    session.send_apdu('00B0000002')
    assert session.apdu_log()[-1].response == '0001'
    assert not session.apdu_log()[-1].masked


@pytest.mark.parametrize('ins', ['20', '24', '26', '28', '2c', '88', '82'])
def test_credential_payloads_and_key_responses_are_masked(session, ins):
    payload = '3132333435363738'
    session._trace('00' + ins + '000008' + payload, TEST_K, '9000')
    entry = session.apdu_log()[-1]
    assert payload not in entry.command and entry.response == '**' and entry.masked


def test_secret_reads_writes_and_unknown_raw_selection_stay_masked(session):
    session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
    secret = session.read_file(USIM + 'EF.USIM_AUTH_KEY')
    assert secret.secret
    assert session.apdu_log()[-1].response == '**'
    raw = '14' + '12' * 16 + '34' * 16
    result = session.apply(ChangeSet('keys', [Change(secret.path, raw, secret.raw, secret=True)]), confirmed=True)
    assert result.ok
    entries = session.apdu_log()
    assert all(not e.masked for e in entries if e.command[2:4] == 'A4')
    trace = str(entries)
    for secret_value in (TEST_K, TEST_OPC, raw, '3132333435363738'):
        assert secret_value not in trace.lower()
    session.read_file(USIM + 'EF.ACC')
    session.send_apdu('00A40004026F78')
    session.send_apdu('00B0000002')
    assert session.apdu_log()[-1].masked


def test_vendor_command_invalidates_public_log_classification(session, monkeypatch):
    session.read_file(USIM + 'EF.ACC')
    session._pre_snapshot = 'synthetic-snapshot-already-created'
    monkeypatch.setattr(session._io, 'transmit_unrestricted',
                        lambda command: session._io._reply(command, TEST_K))
    session.send_apdu_unrestricted('80A4000008' + '31' * 8, confirmed=True)
    assert session.apdu_log()[-1].masked
    session.send_apdu_unrestricted('00B0000010', confirmed=True)
    assert session.apdu_log()[-1].response == '**'


@pytest.mark.parametrize('command', ['00B0800100', '00B2010C00', '00D6800101AA', '00DC010C01AA'])
def test_short_file_identifier_traffic_stays_masked(session, monkeypatch, command):
    session.read_file(USIM + 'EF.ACC')
    session._pre_snapshot = 'synthetic-snapshot-already-created'
    monkeypatch.setattr(session._io, 'transmit_unrestricted',
                        lambda command: session._io._reply(command, TEST_K))
    session.send_apdu_unrestricted(command, confirmed=True)
    assert session.apdu_log()[-1].masked and session.apdu_log()[-1].response == '**'


@pytest.mark.parametrize('sw', ['610f', '6a82'])
def test_raw_select_continuation_or_failure_invalidates_public_log_context(session, monkeypatch, sw):
    session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
    session.read_file(USIM + 'EF.ACC')
    monkeypatch.setattr(session._io, 'transmit', lambda command: session._io._reply(
        command, TEST_K if command[2:4] == 'b0' else '', sw if command[2:4] == 'a4' else '9000'))
    session.send_apdu('00a40004026f78')
    session.send_apdu('00b0000010')
    assert session.apdu_log()[-1].response == '**'


def test_failed_symbolic_select_invalidates_public_log_context(session, monkeypatch):
    session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
    session.read_file(USIM + 'EF.ACC')

    def fail_select(path):
        raise CardIOError('6a82')

    monkeypatch.setattr(session._io, 'select', fail_select)
    session.read_file(USIM + 'EF.SPN')
    monkeypatch.setattr(session._io, 'transmit', lambda command: session._io._reply(command, TEST_K))
    session.send_apdu('00b0000010')
    assert session.apdu_log()[-1].response == '**'
