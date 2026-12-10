"""Real pySim runtime/commands over replay-only LinkBase. Never import PcscSimLink."""
import pytest
from pySim.transport import LinkBase
from pySim.runtime import RuntimeState
from netlabs_sim_studio.engine.pcsc_io import PcscCardIO
from netlabs_sim_studio.engine.io import CardIOError

# MF: shareable DF; EF: transparent, ten bytes. Both are standard FCP templates.
DF = '62088202382183023f00'
EF = '620b8202412183022fe280010a'
PL = '620b8202412183022f05800102'


class ReplayLink(LinkBase):
    """Consume an exact script; no real reader/context exists anywhere in this test."""
    protocol = 1
    def __init__(self, script):
        super().__init__()
        self.script = list(script)
        self.sent = []
        self.resets = 0
        self.disconnected = False

    def _send_apdu(self, command):
        self.sent.append(command.lower())
        expected, data, sw = self.script.pop(0)
        assert command.lower() == expected
        return data, sw

    def send_tpdu(self, command):
        return self._send_apdu(command)

    def connect(self):
        raise AssertionError('Tests must never connect hardware.')

    def wait_for_card(self, **kwargs):
        raise AssertionError('Tests must never access hardware.')

    def get_atr(self):
        return '3b00'

    def _reset_card(self):
        self.resets += 1
        return 1

    def disconnect(self):
        self.disconnected = True

    def __str__(self):
        return 'scripted test transport'


def runtime_factory(card, profile):
    # Test MF file operations on the actual RuntimeState without AID discovery.
    profile.applications = []
    return RuntimeState(card, profile)


def make_io(tail=()):
    # RuntimeState SELECTs MF before addons, after addons, and after reset.
    script = [('00a40004023f0000', DF, '9000')] * 3 + list(tail)
    link = ReplayLink(script)
    io = PcscCardIO(link, runtime_factory=runtime_factory)
    return io, link


def test_actual_runtime_initialization():
    io, link = make_io()
    assert link.script == []
    assert link.resets == 1
    assert 'MF/EF.ICCID' in io.list_tree()
    io.close()
    assert link.disconnected


def test_security_raw_single_attempt_and_trace():
    script = [('0020000a', '', '6f00'), ('0020000a083132333435363738', '', '63c9')]
    io, link = make_io(script)
    trace = []
    io.set_trace(lambda *entry: trace.append(entry))
    assert io.transmit('0020000a') == ('', '6f00')
    assert io.transmit('0020000a083132333435363738') == ('', '63c9')
    assert len(trace) == 2 and not link.script


def test_security_t0_no_6c_retry():
    io, link = make_io([('0020000a00', '', '6f00'), ('0020000a083132333435363738', '', '6c08')])
    link.protocol = 0
    assert io.transmit('0020000a') == ('', '6f00')
    assert io.transmit('0020000a083132333435363738') == ('', '6c08')
    assert not link.script


def test_select_read_and_pysim_decode():
    # read_binary reselects the selected EF to obtain size, then READ BINARY.
    io, link = make_io([
        ('00a40004023f0000', DF, '9000'),
        ('00a40004022fe200', EF, '9000'),
        ('00a40004022fe200', EF, '9000'),
        ('00b000000a', '988812010000000010f7', '9000'),
    ])
    assert io.select('MF/EF.ICCID').size == 10
    raw = io.read_binary()
    assert io.decode(raw)['iccid'] == '8988211000000000017'
    assert not link.script


def test_status_exception_is_safe():
    io, link = make_io([('00a40004023f0000', DF, '9000'),
                        ('00a40004022f0500', '', '6a82'),
                        ('00a40004023f0000', DF, '9000'),
                        ('00a40004023f0000', DF, '9000')])
    with pytest.raises(CardIOError, match='6A82'):
        io.select('MF/EF.PL')
    assert not link.script


def test_missing_application_is_missing_file():
    io, link = make_io()
    with pytest.raises(CardIOError, match='6A82'):
        io.select('MF/ADF.ISIM/EF.IMPI')
    assert not link.script


def test_update_uses_real_pysim_commands():
    io, link = make_io([
        ('00a40004023f0000', DF, '9000'),
        ('00a40004022f0500', PL, '9000'),
        ('00a40004022f0500', PL, '9000'),
        ('00a40004022f0500', PL, '9000'),
        ('00d6000002656e', '', '9000'),
    ])
    io.select('MF/EF.PL')
    io.update_binary('656e')
    assert not link.script


def test_auth_case4_and_masked_session_trace():
    from netlabs_sim_studio.api import CardInfo, ReaderInfo
    from netlabs_sim_studio.engine.base import BaseSession
    rand = '11' * 16
    autn = '22' * 16
    raw = 'dc0e' + '33' * 14
    io, link = make_io([('008800812210' + rand + '10' + autn + '00', raw, '9000')])
    session = BaseSession(io, CardInfo(ReaderInfo(0, 'Replay', True), '3B00', '12345', 'generic', 'Generic', ['ADF.USIM'], False))
    # This test focuses on APDU framing; application SELECT is exercised by RuntimeState tests.
    assert io.transmit('008800812210' + rand + '10' + autn) == (raw, '9000')
    assert session.apdu_log()[-1].response == '**'
    assert rand not in session.apdu_log()[-1].command.lower()
    assert not link.script


def test_arr_update_rules_decoded_and_restored():
    from pySim.ts_102_221 import CardProfileUICC
    # FCP references MF/EF.ARR record 1.
    fcp = CardProfileUICC.decode_select_response('62108202412183022f058001028b032f0601')
    io, link = make_io()
    class ArrLchan:
        selected = []
        def select(self, path):
            self.selected.append(path)
            return {}
        def read_record(self, record):
            assert record == 1
            return '8001019000800102a40683010a950108', '9000'
    io.lchan = ArrLchan()
    access = io._access('MF/EF.PL', fcp)
    assert access == {'read': 'ALW', 'update': 'ADM1'}
    assert io.lchan.selected == ['MF/2f06', 'MF/EF.PL']
    assert io._access('MF/EF.PL', fcp) == access
    assert len(io.lchan.selected) == 2
