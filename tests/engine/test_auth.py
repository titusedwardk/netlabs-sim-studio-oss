import pytest
from netlabs_sim_studio.engine.fake import FakeCardService, TEST_K, TEST_OPC
from netlabs_sim_studio.api import NotAllowed

RAND = bytes.fromhex('23553cbe9637a89d218ae64dae47bf35')
AUTN = bytes.fromhex('55f328b43577b9b94a9ffac354dfafb3')


@pytest.mark.parametrize('raw,sw,kind', [
    ('db08' + 'aa' * 8 + '10' + 'bb' * 16 + '10' + 'cc' * 16 + '08' + 'dd' * 8, '9000', 'success'),
    ('db04' + 'aa' * 4 + '10' + 'bb' * 16 + '10' + 'cc' * 16, '9000', 'success'),
    ('dc0e' + 'ab' * 14, '9000', 'sync_failure'),
    ('', '9862', 'mac_failure'), ('', '9863', 'error'), ('', '9864', 'error'),
    ('db08aa', '9000', 'error'), ('dc00', '9000', 'error'), ('', '9000', 'error'),
    ('db00' + '10' + 'aa' * 16 + '10' + 'bb' * 16, '9000', 'error'),
])
def test_auth_parser_and_masking(monkeypatch, raw, sw, kind):
    s = FakeCardService({0: 'sysmo-sja2'}).connect(0)
    commands = []
    def transmit(command):
        commands.append(command)
        s._io._reply(command, raw, sw)
        return raw, sw
    monkeypatch.setattr(s._io, 'transmit', transmit)
    response = s.authenticate(RAND, AUTN)
    assert response.kind == kind
    assert commands == ['008800812210' + RAND.hex() + '10' + AUTN.hex()]
    assert s.apdu_log()[-1].masked
    if raw:
        assert s.apdu_log()[-1].response == '**'
    assert RAND.hex() not in s.apdu_log()[-1].command.lower()


def test_auth_input_and_application():
    s = FakeCardService({0: 'eastcompeace'}).connect(0)
    with pytest.raises(ValueError):
        s.authenticate(b'bad', AUTN)
    with pytest.raises(ValueError):
        s.authenticate(RAND, AUTN, 'other')
    with pytest.raises(NotAllowed):
        s.authenticate(RAND, AUTN, 'ISIM')


def test_fake_real_crypto_vector():
    crypto = pytest.importorskip('netlabs_sim_studio.crypto.aka')
    vector = crypto.generate_vector(k=TEST_K, opc=TEST_OPC, sqn=int('ff9bb4d0b607', 16), amf='b9b9', rand=RAND)
    def binary(value):
        return bytes.fromhex(value) if isinstance(value, str) else value
    s = FakeCardService({0: 'sysmo-sja2'}).connect(0)
    response = s.authenticate(RAND, binary(vector.autn))
    assert response.kind == 'success'
    assert response.res == 'a54211d5e3ba50bf'
    assert response.ck == 'b40ba9a3c58b2a05bbf0d987b21bf8cb'
    assert response.ik == 'f769bcd751044604127672711c6d3441'
    bad = bytearray(binary(vector.autn))
    bad[-1] ^= 1
    assert s.authenticate(RAND, bytes(bad)).kind == 'mac_failure'
